import streamlit as st
import pandas as pd
from sqlalchemy import create_engine
import os

# Custom CSS for modern enterprise look and feel
st.markdown("""
<style>
    /* Dark Theme Surface */
    .stApp {
        background-color: #0e1117;
        color: #E2E8F0;
    }
    
    /* Metrics Styling */
    [data-testid="stMetric"] {
        background-color: #161b26;
        border: 1px solid #232b3e;
        border-radius: 10px;
        padding: 12px 16px;
    }
    [data-testid="stMetricLabel"] p {
        color: #94a3b8 !important;
        font-size: 0.8rem !important;
        font-weight: 600 !important;
        text-transform: uppercase !important;
        letter-spacing: 0.05em !important;
    }
    [data-testid="stMetricValue"] div {
        color: #f8fafc !important;
        font-weight: 700 !important;
    }

    /* Container Card Styling */
    [data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #141822 !important;
        border: 1px solid #23293a !important;
        border-radius: 12px !important;
        padding: 18px !important;
    }
    
    /* Headers & Subtitles */
    h1, h2, h3, h4 {
        color: #F8FAFC !important;
    }
    
    /* Hide Default Streamlit Menu / Footer */
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}
</style>
""", unsafe_allow_html=True)

# Top Bar Header
viewer = not st.session_state["account"].get("is_analyst")
header_col1, header_col2 = st.columns([3, 1])
with header_col1:
    st.title("Live Transactions")
    if viewer:
        st.caption("Synthetic payment replay using the version 6 XGBoost model and frozen benchmark rules.")
    else:
        st.caption("Real-time fraud surveillance stream, automated rule verdicts & ML inference scoring")

with header_col2:
    st.write("")
    # Popover for clean, non-intrusive filtering
    with st.popover("⚙️ Filter Criteria", use_container_width=True):
        st.markdown("##### Filter Transaction Stream")
        txn_type_filter = st.selectbox(
            "Payment Channel", 
            ["All", "UPI", "Credit Card", "Debit Card", "Wire Transfer"]
        )
        class_filter = st.selectbox(
            "Risk Verdict (Action)", 
            ["All", "ALLOW", "REVIEW", "BLOCK"]
        )
        min_score_filter = st.slider(
            "Minimum Score (>=)", 
            min_value=0.0, 
            max_value=1.0, 
            value=0.0, 
            step=0.05
        )


def get_db_url():
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    if "DATABASE_URL" in st.secrets:
        return st.secrets["DATABASE_URL"]
    raise RuntimeError("Configure DATABASE_URL for the analyst dashboard.")

@st.cache_resource
def get_engine():
    return create_engine(get_db_url())


@st.fragment(run_every=None if viewer else "3s")
def render_live_dashboard():
    query = """
        SELECT 
            transaction_date,
            customer_id,
            amount,
            txn_type,
            merchant,
            merchant_category,
            is_active_vpn,
            is_international,
            final_score as total_risk_score,
            results
        FROM transaction_scores
        ORDER BY transaction_date DESC
        LIMIT 60;
    """
    try:
        if viewer:
            from public_demo import scored_payments
            df = scored_payments()
        else:
            df = pd.read_sql(query, get_engine())
    except Exception as e:
        st.error(f"Error loading transaction stream: {e}")
        return

    if not df.empty:
        # Extract fields from the 'results' JSON column
        df['max_rule_score'] = df['results'].apply(lambda x: x.get('max_rule_score', 0.0) if isinstance(x, dict) else 0.0)
        df['ml_fraud_score'] = df['results'].apply(lambda x: x.get('ml_fraud_score', 0.0) if isinstance(x, dict) else 0.0)
        df['final_action'] = df['results'].apply(lambda x: x.get('final_action', 'UNKNOWN') if isinstance(x, dict) else 'UNKNOWN')
        df['triggered_rules'] = df['results'].apply(lambda x: x.get('triggered_rules', []) if isinstance(x, dict) else [])
        df['ml_narrative'] = df['results'].apply(lambda x: x.get('ml_narrative', 'No narrative provided.') if isinstance(x, dict) else '')
    else:
        df = pd.DataFrame(columns=[
            "transaction_date", "customer_id", "amount", "txn_type", 
            "merchant_category", "max_rule_score", "ml_fraud_score", 
            "total_risk_score", "final_action", "is_active_vpn", 
            "is_international", "triggered_rules", "ml_narrative"
        ])

    # Compute Real-time KPI Stats from current sample
    total_txns = len(df)
    blocked_count = len(df[df['final_action'] == 'BLOCK']) if total_txns > 0 else 0
    review_count = len(df[df['final_action'] == 'REVIEW']) if total_txns > 0 else 0
    block_pct = (blocked_count / total_txns * 100) if total_txns > 0 else 0.0
    review_pct = (review_count / total_txns * 100) if total_txns > 0 else 0.0

    # Top KPI Metrics Strip
    m1, m2, m3, m4 = st.columns(4)
    with m1:
        st.metric("Transactions Streamed", f"{total_txns:,}", delta="Sample replay" if viewer else "Live Ingestion")
    with m2:
        st.metric("Auto-Blocked", f"{blocked_count}", delta=f"{block_pct:.1f}% risk rate", delta_color="inverse")
    with m3:
        st.metric("Review Queue", f"{review_count}", delta=f"{review_pct:.1f}% flagged", delta_color="inverse")
    with m4:
        st.metric("Avg Score (Sample)", f"{df['total_risk_score'].mean():.3f}" if total_txns > 0 else "0.000", delta="Healthy")

    st.write("")

    # Apply Filters from popover
    df_scores = df.copy()
    if txn_type_filter != "All":
        df_scores = df_scores[df_scores['txn_type'] == txn_type_filter]
    if class_filter != "All":
        df_scores = df_scores[df_scores['final_action'] == class_filter]
    if min_score_filter > 0:
        df_scores = df_scores[df_scores['total_risk_score'] >= min_score_filter]

    # Main Split Dashboard View
    col_left, col_right = st.columns([1.8, 1.2])

    # LEFT CONTAINER: Ingestion Feed Table
    with col_left:
        with st.container(height=650, border=True):
            st.markdown("#### Live Ingestion Feed")
            
            selected_event = st.dataframe(
                df_scores[[
                    "customer_id", "merchant_category", "transaction_date", "txn_type", "amount", "total_risk_score", "final_action"
                ]],
                use_container_width=True,
                hide_index=True,
                height=540,
                on_select="rerun",
                selection_mode="single-row",
                column_config={
                    "customer_id": "Customer ID",
                    "merchant_category": "Category",
                    "transaction_date": "Timestamp",
                    "txn_type": "Channel",
                    "amount": st.column_config.NumberColumn("Amount", format="₹%.2f"),
                    "total_risk_score": st.column_config.ProgressColumn("Risk Score", min_value=0.0, max_value=1.0, format="%.3f"),
                    "final_action": "Verdict"
                }
            )

    # RIGHT CONTAINER: Transaction Inspector Drawer
    with col_right:
        with st.container(height=650, border=True):
            st.markdown("#### Transaction Inspector")
            
            selected_rows = selected_event.get("selection", {}).get("rows", [])
            
            if selected_rows and selected_rows[0] < len(df_scores):
                row_idx = selected_rows[0]
                txn_data = df_scores.iloc[row_idx]
                
                # Header with Customer and Verdict badge
                action = txn_data['final_action']
                badge_color = "#f43f5e" if action == "BLOCK" else ("#f59e0b" if action == "REVIEW" else "#10b981")
                
                st.markdown(
                    f"<div style='display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;'>"
                    f"<h3 style='margin:0;'>Customer #{txn_data['customer_id']}</h3>"
                    f"<span style='background-color:{badge_color}22; color:{badge_color}; border:1px solid {badge_color}55; padding:3px 10px; border-radius:6px; font-weight:700; font-size:12px;'>{action}</span>"
                    f"</div>",
                    unsafe_allow_html=True
                )
                st.caption(f"Time: {txn_data['transaction_date']} | Channel: {txn_data['txn_type']} ({txn_data['merchant_category']})")
                
                st.divider()
                
                # Dual Risk Breakdown
                kpi1, kpi2 = st.columns(2)
                with kpi1:
                    st.metric(label="Unified Score", value=f"{txn_data['total_risk_score']:.4f}")
                with kpi2:
                    st.metric(label="Amount", value=f"₹{txn_data['amount']:,.2f}")
                
                st.markdown(f"**Rule Max Score:** `{txn_data['max_rule_score']:.0f}/100` | **XGBoost ML:** `{txn_data['ml_fraud_score']:.4f}`")
                st.write(f"**VPN Anomaly:** {'🔴 Yes' if txn_data['is_active_vpn'] else '🟢 No'} | **International:** {'🔴 Yes' if txn_data['is_international'] else '🟢 No'}")
                
                st.divider()
                
                # Explainability Narrative
                st.markdown("##### ML Explainability")
                st.info(f"{txn_data.get('ml_narrative', 'No narrative provided.')}")
                
                # Rule Triggers
                st.markdown("##### Policy Rule Audit Log")
                rules = txn_data['triggered_rules']
                if isinstance(rules, list) and len(rules) > 0:
                    for r in rules:
                        if isinstance(r, dict):
                            r_name = r.get('rule_name', 'Rule')
                            r_score = r.get('score_impact', 0)
                            r_desc = r.get('description', 'Policy limit hit')
                        else:
                            r_name = str(r)
                            r_score = "+"
                            r_desc = "Triggered deterministic condition"
                        st.error(f"⚠️ **{r_name}** ({r_score}) - {r_desc}")
                elif txn_data['ml_fraud_score'] >= 0.70:
                    st.error(f"⚠️ **ML Behavioral Anomaly**: Score {txn_data['ml_fraud_score']:.4f}")
                    st.caption("Statistical deviation detected by XGBoost model.")
                else:
                    st.success("No policy violations detected.")
                    
            else:
                st.info("👈 Select any row from the Live Ingestion Feed to inspect full risk breakdown, ML narrative, and rule hits.")

# Execute fragment
render_live_dashboard()
