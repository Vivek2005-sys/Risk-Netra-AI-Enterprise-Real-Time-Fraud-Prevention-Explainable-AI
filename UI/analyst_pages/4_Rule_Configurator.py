import streamlit as st
import pandas as pd
import json
import os
import uuid
from sqlalchemy import create_engine, text

# Custom Styling
st.markdown("""
<style>
    .stApp {
        background-color: #0e1117;
        color: #E2E8F0;
    }
    [data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #141822 !important;
        border: 1px solid #23293a !important;
        border-radius: 12px !important;
        padding: 18px !important;
    }
    h1, h2, h3, h4 {
        color: #F8FAFC !important;
    }
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}
</style>
""", unsafe_allow_html=True)

# Header
st.title("⚡ Rules Studio")
st.caption("Define and manage business rules for fraud detection using condition groups.")

viewer = not st.session_state["account"].get("is_analyst")

def get_db_url():
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    if "DATABASE_URL" in st.secrets:
        return st.secrets["DATABASE_URL"]
    raise RuntimeError("Configure DATABASE_URL for the analyst dashboard.")

@st.cache_resource
def get_engine():
    return create_engine(get_db_url())


def get_rules():
    with engine.connect() as conn:
        df = pd.read_sql("SELECT * FROM rules ORDER BY rule_name", conn)
    return df

if viewer:
    from public_demo import sample_rules
    df_rules = sample_rules()
else:
    engine = get_engine()
    df_rules = get_rules()

# Clean, simple fields without technical category tags
RAW_FIELDS = {
    "p30d_avg_amount": {"label": "Average spend over the previous 30 days", "type": "number"},
    "p7d_sum_amount": {"label": "Total spend over the previous 7 days", "type": "number"},
    "p30d_txn_count": {"label": "Payments in the previous 30 days", "type": "number"},
    "txn_count_1hr": {"label": "Payments in the last hour, including this payment", "type": "number"},
    "amount": {"label": "Transaction Amount (₹)", "type": "number"},
    "txn_type": {"label": "Payment Channel", "type": "category", "options": ["UPI", "Credit Card", "Debit Card", "Wire Transfer"]},
    "merchant_category": {"label": "Merchant Category", "type": "category", "options": ["Retail", "Financial Services", "Electronics", "Groceries", "Gambling", "Crypto", "Entertainment", "Travel"]},
    "merchant": {"label": "Merchant Name", "type": "text"},
    "is_active_vpn": {"label": "VPN Used", "type": "boolean"},
    "is_international": {"label": "International Transaction", "type": "boolean"},
    "hour": {"label": "Hour of Day (0-23)", "type": "number"},
    "customer_persona_type": {"label": "Customer Spender Type", "type": "category", "options": ["Daily Spender", "Low Spender", "High Volume", "Occasional Spender"]},
    "customer_usual_login_device": {"label": "Customer Device", "type": "text"},
    "customer_primary_city": {"label": "Customer Home City", "type": "text"},
}

NUMERIC_OPERATORS = {
    ">=": "is greater than or equal (>=)",
    ">": "is strictly greater than (>)",
    "==": "is equal to (==)",
    "<=": "is less than or equal (<=)",
    "<": "is strictly less than (<)",
    "!=": "is not equal (!=)"
}

CATEGORY_OPERATORS = {
    "==": "is equal to (==)",
    "!=": "is not equal (!=)"
}

# Helper: Parse existing JSONLogic into condition groups (list of lists of clauses)
def parse_logic_to_groups(logic):
    if not isinstance(logic, dict):
        return [[{"field": "amount", "op": ">=", "val": 50000.0}]]

    def extract_single(subdict):
        for op in [">=", ">", "==", "<=", "<", "!="]:
            if op in subdict and isinstance(subdict[op], list) and len(subdict[op]) == 2:
                left = subdict[op][0]
                right = subdict[op][1]
                field = left.get("var", "amount") if isinstance(left, dict) else "amount"
                val = right.get("var", 0) if isinstance(right, dict) else right
                return {"field": field, "op": op, "val": val}
        return None

    def extract_group(g_logic):
        clauses = []
        if isinstance(g_logic, dict) and "and" in g_logic and isinstance(g_logic["and"], list):
            for item in g_logic["and"]:
                c = extract_single(item)
                if c:
                    clauses.append(c)
        else:
            c = extract_single(g_logic)
            if c:
                clauses.append(c)
        return clauses if clauses else [{"field": "amount", "op": ">=", "val": 50000.0}]

    groups = []
    if "or" in logic and isinstance(logic["or"], list):
        for g_item in logic["or"]:
            groups.append(extract_group(g_item))
    else:
        groups.append(extract_group(logic))

    return groups if groups else [[{"field": "amount", "op": ">=", "val": 50000.0}]]

# Helper: Build JSONLogic and parameters from condition groups (AND inside groups, OR between groups)
def build_jsonlogic_from_groups(groups):
    compiled_groups = []
    parameters = {}
    param_counter = 1

    for g_idx, group in enumerate(groups):
        compiled_subs = []
        for c in group:
            f = c["field"]
            op = c["op"]
            v = c["val"]
            f_meta = RAW_FIELDS.get(f, {"type": "number"})

            if f_meta["type"] == "boolean":
                compiled_subs.append({op: [{"var": f}, bool(v)]})
            elif f_meta["type"] == "category" or f_meta["type"] == "text":
                compiled_subs.append({op: [{"var": f}, str(v)]})
            else:
                param_key = f"{f}_threshold_{param_counter}"
                param_counter += 1
                try:
                    numeric_val = float(v)
                except:
                    numeric_val = 0.0
                parameters[param_key] = numeric_val
                compiled_subs.append({op: [{"var": f}, {"var": f"parameters.{param_key}"}]})

        if len(compiled_subs) == 1:
            compiled_groups.append(compiled_subs[0])
        elif len(compiled_subs) > 1:
            compiled_groups.append({"and": compiled_subs})

    if len(compiled_groups) == 1:
        return compiled_groups[0], parameters
    elif len(compiled_groups) > 1:
        return {"or": compiled_groups}, parameters
    else:
        return {">=": [{"var": "amount"}, 50000.0]}, {}


col_left, col_right = st.columns([1.1, 2.0])

# ==========================================
# LEFT COLUMN: LIST OF RULES
# ==========================================
with col_left:
    with st.container(height=720, border=True):
        st.markdown(f"#### List of Rules ({len(df_rules)})")
        
        search_term = st.text_input("🔍 Search Rule", placeholder="e.g. Credit Card or Amount")
        
        if not viewer and st.button("➕ Create New Rule", use_container_width=True):
            st.session_state.selected_rule_id = "NEW_RULE"
            st.session_state.new_group_count = 1
            st.session_state.new_g1_count = 1
            st.session_state.new_g2_count = 1
            st.rerun()
            
        st.divider()
        
        if search_term:
            df_display = df_rules[df_rules['rule_name'].str.contains(search_term, case=False, regex=False)]
        else:
            df_display = df_rules
            
        selected_rule_id = st.session_state.get('selected_rule_id', df_display.iloc[0]['id'] if not df_display.empty else None)
        
        for idx, row in df_display.iterrows():
            score_badge = f"+{row['score_impact']:.0f} pts"
            status_dot = "🟢" if row['is_active'] else "⚪"
            
            button_label = f"{status_dot} {row['rule_name']} ({score_badge})"
            if st.button(button_label, key=f"sel_{row['id']}", use_container_width=True):
                st.session_state.selected_rule_id = row['id']
                st.session_state.pop("edit_groups", None)
                st.rerun()


# ==========================================
# RIGHT COLUMN: VISUAL CONDITION GROUP BUILDER
# ==========================================
with col_right:
    with st.container(height=720, border=True):
        if not selected_rule_id or df_rules.empty:
            st.info("No matching rule." if viewer else "Select a rule from the left panel or click '➕ Create New Rule' to start.")
        
        elif viewer:
            rule = df_rules.loc[df_rules["id"] == selected_rule_id].iloc[0]
            st.subheader(rule["rule_name"])
            st.metric("Score impact", f"{rule['score_impact']:.0f} / 100")
            st.markdown("##### Rule conditions")
            for index, group in enumerate(parse_logic_to_groups(rule["logic"])):
                if index:
                    st.markdown("**OR**")
                with st.container(border=True):
                    for position, clause in enumerate(group):
                        field = clause["field"]
                        label = RAW_FIELDS.get(field, {}).get("label", field)
                        value = clause["val"]
                        if isinstance(value, str) and value.startswith("parameters."):
                            value = rule["parameters"].get(value.split(".", 1)[1], value)
                        prefix = "AND " if position else ""
                        st.text(f"{prefix}{label} {clause['op']} {value}")
            with st.expander("View benchmark rule"):
                st.json({"logic": rule["logic"], "parameters": rule["parameters"]})
        elif selected_rule_id == "NEW_RULE":
            st.markdown("### ➕ Create New Rule")
            
            col_n, col_d = st.columns([1.5, 2])
            with col_n:
                rule_name = st.text_input("Rule Name (Unique)", value="Credit_Card_Or_Crypto_Risk")
            with col_d:
                desc = st.text_input("Description", value="Flags transactions matching condition groups")
                
            col_act, col_sc = st.columns(2)
            with col_act:
                is_active = st.toggle("Rule Active in Production", value=True)
            with col_sc:
                score_impact = st.number_input("Score Impact (+ Points / 100)", min_value=1.0, max_value=100.0, value=50.0, step=5.0)

            st.divider()
            st.markdown("##### Rule Conditions")
            
            group_count = st.session_state.get("new_group_count", 1)
            all_groups = []

            for g in range(group_count):
                if g > 0:
                    st.markdown("<div style='text-align:center; margin:8px 0;'><span style='background:#1e2535; color:#f59e0b; border:1px solid rgba(245,158,11,0.3); padding:2px 14px; border-radius:12px; font-size:11px; font-weight:bold;'>OR</span></div>", unsafe_allow_html=True)

                st.markdown(f"**Group {g+1}**")
                
                cond_count_key = f"new_g{g+1}_count"
                c_count = st.session_state.get(cond_count_key, 2 if g == 0 else 1)
                group_clauses = []

                for c_i in range(c_count):
                    if c_i > 0:
                        st.markdown("<div style='text-align:center; margin:2px 0;'><span style='color:#38bdf8; font-size:10px; font-weight:bold;'>AND</span></div>", unsafe_allow_html=True)
                    
                    c_f, c_o, c_v = st.columns([1.5, 1.2, 1.2])
                    with c_f:
                        f_key = st.selectbox("Field", options=list(RAW_FIELDS.keys()), key=f"new_g{g}_f{c_i}", format_func=lambda x: RAW_FIELDS[x]['label'])
                        f_meta = RAW_FIELDS[f_key]
                    with c_o:
                        ops = CATEGORY_OPERATORS if f_meta["type"] in ["category", "boolean", "text"] else NUMERIC_OPERATORS
                        o_key = st.selectbox("Operator", options=list(ops.keys()), key=f"new_g{g}_o{c_i}", format_func=lambda x: ops[x])
                    with c_v:
                        if f_meta["type"] == "category":
                            v = st.selectbox("Value", options=f_meta["options"], key=f"new_g{g}_v{c_i}")
                        elif f_meta["type"] == "boolean":
                            v = st.selectbox("Value", [True, False], key=f"new_g{g}_v{c_i}")
                        elif f_meta["type"] == "number":
                            v = st.number_input("Value", value=50000.0 if "amount" in f_key else 0.0, step=500.0, key=f"new_g{g}_v{c_i}")
                        else:
                            v = st.text_input("Value", value="Samsung", key=f"new_g{g}_v{c_i}")

                    group_clauses.append({"field": f_key, "op": o_key, "val": v})

                all_groups.append(group_clauses)

                # Add condition inside group
                btn_g_add, btn_g_rem, _ = st.columns([1.2, 1.2, 2])
                with btn_g_add:
                    if st.button(f"➕ Add Condition to Group {g+1}", key=f"btn_add_c_g{g}"):
                        st.session_state[cond_count_key] = c_count + 1
                        st.rerun()
                with btn_g_rem:
                    if c_count > 1:
                        if st.button(f"➖ Remove from Group {g+1}", key=f"btn_rem_c_g{g}"):
                            st.session_state[cond_count_key] = c_count - 1
                            st.rerun()

            # Add or remove condition group (OR)
            st.write("")
            b_grp_add, b_grp_rem, _ = st.columns([1.5, 1.5, 1.5])
            with b_grp_add:
                if st.button("➕ Add Condition Group (OR)", use_container_width=True):
                    st.session_state.new_group_count = group_count + 1
                    st.rerun()
            with b_grp_rem:
                if group_count > 1:
                    if st.button("➖ Remove Last Group", use_container_width=True):
                        st.session_state.new_group_count = group_count - 1
                        st.rerun()

            compiled_logic, compiled_params = build_jsonlogic_from_groups(all_groups)

            st.write("")
            with st.expander("⚙️ View Auto-Generated JSON Logic", expanded=False):
                st.code(json.dumps(compiled_logic, indent=2), language="json")

            if st.button("💾 Save Rule to Database", type="primary", use_container_width=True):
                new_id = str(uuid.uuid4())
                with engine.begin() as conn:
                    query = text("""
                        INSERT INTO rules (id, rule_name, description, is_active, score_impact, parameters, logic)
                        VALUES (:id, :rule_name, :description, :is_active, :score_impact, :parameters, :logic)
                    """)
                    conn.execute(query, {
                        "id": new_id,
                        "rule_name": rule_name,
                        "description": desc,
                        "is_active": is_active,
                        "score_impact": score_impact,
                        "parameters": json.dumps(compiled_params),
                        "logic": json.dumps(compiled_logic)
                    })
                st.success(f"Rule '{rule_name}' successfully created!")
                st.session_state.selected_rule_id = new_id
                st.rerun()

        else:
            rule_data = df_rules[df_rules['id'] == selected_rule_id].iloc[0]
            
            st.markdown(f"### ⚙️ Rule: `{rule_data['rule_name']}`")
            
            col_n, col_d = st.columns([1.5, 2])
            with col_n:
                rule_name = st.text_input("Rule Name", value=rule_data['rule_name'])
            with col_d:
                desc = st.text_input("Description", value=rule_data['description'])
                
            col_act, col_sc = st.columns(2)
            with col_act:
                is_active = st.toggle("Rule Active in Production", value=bool(rule_data['is_active']))
            with col_sc:
                score_impact = st.number_input("Score Impact (+ Points / 100)", min_value=1.0, max_value=100.0, value=float(rule_data['score_impact']), step=5.0)

            st.divider()
            st.markdown("##### Rule Conditions")
            
            existing_groups = parse_logic_to_groups(rule_data['logic'])
            
            # Edit Group count in session state
            grp_key = f"edit_grp_count_{selected_rule_id}"
            if grp_key not in st.session_state:
                st.session_state[grp_key] = len(existing_groups)
            group_count = max(st.session_state[grp_key], len(existing_groups))

            all_groups = []

            for g in range(group_count):
                if g > 0:
                    st.markdown("<div style='text-align:center; margin:8px 0;'><span style='background:#1e2535; color:#f59e0b; border:1px solid rgba(245,158,11,0.3); padding:2px 14px; border-radius:12px; font-size:11px; font-weight:bold;'>OR</span></div>", unsafe_allow_html=True)

                st.markdown(f"**Group {g+1}**")
                
                curr_group_data = existing_groups[g] if g < len(existing_groups) else [{"field": "amount", "op": ">=", "val": 50000.0}]
                c_count_key = f"edit_g{g}_count_{selected_rule_id}"
                if c_count_key not in st.session_state:
                    st.session_state[c_count_key] = len(curr_group_data)
                
                c_count = max(st.session_state[c_count_key], len(curr_group_data))
                group_clauses = []

                for c_i in range(c_count):
                    if c_i > 0:
                        st.markdown("<div style='text-align:center; margin:2px 0;'><span style='color:#38bdf8; font-size:10px; font-weight:bold;'>AND</span></div>", unsafe_allow_html=True)
                    
                    default_clause = curr_group_data[c_i] if c_i < len(curr_group_data) else {"field": "amount", "op": ">=", "val": 50000.0}
                    cur_field = default_clause.get("field", "amount")
                    if cur_field not in RAW_FIELDS:
                        cur_field = "amount"

                    c_f, c_o, c_v = st.columns([1.5, 1.2, 1.2])
                    with c_f:
                        f_key = st.selectbox(
                            "Field", 
                            options=list(RAW_FIELDS.keys()), 
                            index=list(RAW_FIELDS.keys()).index(cur_field),
                            format_func=lambda x: RAW_FIELDS[x]['label'],
                            key=f"edit_g{g}_f{c_i}_{selected_rule_id}"
                        )
                        f_meta = RAW_FIELDS[f_key]
                    with c_o:
                        ops = CATEGORY_OPERATORS if f_meta["type"] in ["category", "boolean", "text"] else NUMERIC_OPERATORS
                        cur_op = default_clause.get("op", ">=")
                        op_idx = list(ops.keys()).index(cur_op) if cur_op in ops else 0
                        o_key = st.selectbox("Operator", options=list(ops.keys()), index=op_idx, format_func=lambda x: ops[x], key=f"edit_g{g}_o{c_i}_{selected_rule_id}")
                    with c_v:
                        cur_v = default_clause.get("val", 0)
                        if f_meta["type"] == "category":
                            cat_idx = f_meta["options"].index(str(cur_v)) if str(cur_v) in f_meta["options"] else 0
                            v = st.selectbox("Value", options=f_meta["options"], index=cat_idx, key=f"edit_g{g}_v{c_i}_{selected_rule_id}")
                        elif f_meta["type"] == "boolean":
                            v = st.selectbox("Value", [True, False], index=0 if bool(cur_v) else 1, key=f"edit_g{g}_v{c_i}_{selected_rule_id}")
                        elif f_meta["type"] == "number":
                            try:
                                num_v = float(cur_v)
                            except:
                                num_v = 50000.0
                            v = st.number_input("Value", value=num_v, step=500.0, key=f"edit_g{g}_v{c_i}_{selected_rule_id}")
                        else:
                            v = st.text_input("Value", value=str(cur_v), key=f"edit_g{g}_v{c_i}_{selected_rule_id}")

                    group_clauses.append({"field": f_key, "op": o_key, "val": v})

                all_groups.append(group_clauses)

                btn_g_add, btn_g_rem, _ = st.columns([1.2, 1.2, 2])
                with btn_g_add:
                    if st.button(f"➕ Add Condition to Group {g+1}", key=f"btn_edit_add_c_g{g}"):
                        st.session_state[c_count_key] = c_count + 1
                        st.rerun()
                with btn_g_rem:
                    if c_count > 1:
                        if st.button(f"➖ Remove from Group {g+1}", key=f"btn_edit_rem_c_g{g}"):
                            st.session_state[c_count_key] = c_count - 1
                            st.rerun()

            st.write("")
            b_grp_add, b_grp_rem, _ = st.columns([1.5, 1.5, 1.5])
            with b_grp_add:
                if st.button("➕ Add Condition Group (OR)", use_container_width=True, key="btn_add_grp_edit"):
                    st.session_state[grp_key] = group_count + 1
                    st.rerun()
            with b_grp_rem:
                if group_count > 1:
                    if st.button("➖ Remove Last Group", use_container_width=True, key="btn_rem_grp_edit"):
                        st.session_state[grp_key] = group_count - 1
                        st.rerun()

            compiled_logic, compiled_params = build_jsonlogic_from_groups(all_groups)

            st.write("")
            with st.expander("⚙️ View Auto-Generated JSON Logic", expanded=False):
                st.code(json.dumps(compiled_logic, indent=2), language="json")

            b_del, b_save = st.columns([1, 2])
            with b_del:
                if st.button("🗑️ Delete Rule", use_container_width=True):
                    with engine.begin() as conn:
                        conn.execute(text("DELETE FROM rules WHERE id = :id"), {"id": selected_rule_id})
                    st.success("Rule deleted.")
                    st.session_state.selected_rule_id = None
                    st.rerun()
            with b_save:
                if st.button("💾 Save Rule", type="primary", use_container_width=True):
                    with engine.begin() as conn:
                        query = text("""
                            UPDATE rules 
                            SET rule_name = :rule_name,
                                description = :description,
                                is_active = :is_active,
                                score_impact = :score_impact,
                                parameters = :parameters,
                                logic = :logic
                            WHERE id = :id
                        """)
                        conn.execute(query, {
                            "rule_name": rule_name,
                            "description": desc,
                            "is_active": is_active,
                            "score_impact": score_impact,
                            "parameters": json.dumps(compiled_params),
                            "logic": json.dumps(compiled_logic),
                            "id": selected_rule_id
                        })
                    st.success("Rule saved successfully!")
                    st.rerun()
