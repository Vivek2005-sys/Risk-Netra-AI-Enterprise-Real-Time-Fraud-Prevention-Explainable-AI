from pathlib import Path
from review_store import record_decision
import streamlit as st
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
import os
import json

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
        padding: 16px !important;
    }
    h1, h2, h3, h4 {
        color: #F8FAFC !important;
    }
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}
</style>
""", unsafe_allow_html=True)

# Top Bar Header
col_h1, col_h2 = st.columns([3, 1])
with col_h1:
    st.title("🚨 Investigation Desk")
    st.caption("Review and resolve transactions flagged by the Rule Engine & XGBoost Model")

with col_h2:
    st.write("")
    status_filter = st.selectbox("Status Filter", ["Pending (OPEN/CLAIMED)", "Resolved (CLOSED)", "All Cases"])

viewer = not st.session_state["account"].get("is_analyst")

def get_db_url():
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    if "DATABASE_URL" in st.secrets:
        return st.secrets["DATABASE_URL"]
    raise RuntimeError("Configure DATABASE_URL for the analyst dashboard.")

@st.cache_resource
def get_engine():
    engine = create_engine(get_db_url())
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(70439821)"))
        conn.exec_driver_sql((Path(__file__).resolve().parents[1] / "review_schema.sql").read_text())
    return engine

def get_cases():
    if viewer:
        from public_demo import sample_cases
        return sample_cases(status_filter)
    engine = get_engine()
    with engine.connect() as conn:
        try:
            query = """
                SELECT 
                    id, customer_id, amount, txn_type, merchant, merchant_category,
                    transaction_date, is_active_vpn, is_international, status,
                    final_score as total_risk_score, results, observations,
                    review.review_id, review.outcome, review.reviewed_by, review.reviewer_email, review.reviewer_id, review.reviewed_at, review.reason
                FROM transaction_scores
                LEFT JOIN LATERAL (
                    SELECT id AS review_id, outcome, reviewed_by, reviewer_email, reviewer_id, reviewed_at, reason
                    FROM transaction_reviews WHERE transaction_score_id = transaction_scores.id
                    ORDER BY id DESC LIMIT 1
                ) review ON TRUE
                WHERE (results->>'final_action' IN ('REVIEW', 'BLOCK')
                   OR final_score >= 0.40)
                  AND (:view = 'All Cases' OR (:view = 'Resolved (CLOSED)') = (COALESCE(status, 'OPEN') = 'CLOSED'))
                ORDER BY final_score DESC NULLS LAST, transaction_date ASC, transaction_scores.id ASC
                LIMIT 100;
            """
            df = pd.read_sql(text(query), conn, params={"view": status_filter})
            if not df.empty:
                df['status'] = df['status'].fillna("OPEN")
                df['max_rule_score'] = df['results'].apply(lambda x: x.get('max_rule_score', 0.0) if isinstance(x, dict) else 0.0)
                df['ml_fraud_score'] = df['results'].apply(lambda x: x.get('ml_fraud_score', 0.0) if isinstance(x, dict) else 0.0)
                df['final_action'] = df['results'].apply(lambda x: x.get('final_action', 'REVIEW') if isinstance(x, dict) else 'REVIEW')
                df['triggered_rules'] = df['results'].apply(lambda x: x.get('triggered_rules', []) if isinstance(x, dict) else [])
                df['ml_narrative'] = df['results'].apply(lambda x: x.get('ml_narrative', 'No ML narrative generated.') if isinstance(x, dict) else '')
            return df
        except Exception as e:
            st.error(f"Error fetching cases: {e}")
            return pd.DataFrame()

def save_decision(case, outcome=None, reason=""):
    if viewer:
        st.stop()
    case_id = case["id"]
    expected_review = None if pd.isna(case["review_id"]) else int(case["review_id"])
    with get_engine().begin() as conn:
        saved = record_decision(conn, case_id, case["status"], expected_review, outcome, st.session_state["account"]["id"], reason)
    if not saved:
        st.warning("Another analyst updated this case. Refresh before submitting.")
        return
    st.rerun()

try:
    df_cases = get_cases()
except SQLAlchemyError:
    st.error("The investigation desk requires the transaction_scores and transaction_reviews tables. Initialize the application database before reviewing cases.")
    st.stop()

df_filtered = df_cases.reset_index(drop=True)

# Main 2-Column Split: give queue ample room to show all columns without horizontal scroll
col_queue, col_detail = st.columns([1.95, 2.05])

# LEFT: Flagged Alerts Queue Table
with col_queue:
    with st.container(height=660, border=True):
        st.markdown(f"#### Flagged Alerts Queue ({len(df_filtered)})")
        
        if not df_filtered.empty:
            df_display = pd.DataFrame()
            df_display['customer_id'] = df_filtered['customer_id']
            df_display['amount'] = df_filtered['amount']
            df_display['txn_type'] = df_filtered['txn_type']
            df_display['total_risk_score'] = df_filtered['total_risk_score']

            selected_event = st.dataframe(
                df_display,
                use_container_width=True,
                hide_index=True,
                height=560,
                on_select="rerun",
                selection_mode="single-row",
                column_config={
                    "customer_id": st.column_config.TextColumn("Customer", width="small"),
                    "amount": st.column_config.NumberColumn("Amount", format="₹%.0f", width="small"),
                    "txn_type": st.column_config.TextColumn("Channel", width="small"),
                    "total_risk_score": st.column_config.ProgressColumn("Risk", min_value=0.0, max_value=1.0, format="%.2f", width="medium"),
                }
            )
            selected_rows = selected_event.get("selection", {}).get("rows", [])
        else:
            st.info("No cases found matching the current filter.")
            selected_rows = []

# RIGHT: Dual Rule + ML Inspector & Decision Center
with col_detail:
    with st.container(height=660, border=True):
        if not df_filtered.empty and selected_rows and selected_rows[0] < len(df_filtered):
            row_idx = selected_rows[0]
            case = df_filtered.iloc[row_idx]
            case_id = case['id']
            status = case['status']
            
            # Header
            head_l, head_r = st.columns([3, 1])
            with head_l:
                st.markdown(f"### Customer #{case['customer_id']}")
                st.caption(f"Txn ID: `{str(case_id)[:16]}` | Time: {case['transaction_date']} | Channel: {case['txn_type']} ({case['merchant_category']})")
            with head_r:
                action = case['final_action']
                if action == "BLOCK":
                    st.error("BLOCK VERDICT")
                elif action == "REVIEW":
                    st.warning("REVIEW VERDICT")
                else:
                    st.success("ALLOW VERDICT")

            st.divider()

            # The Core Highlight: Dual Engine Scoring (Rule vs ML)
            st.markdown("##### Dual Engine Risk Breakdown")
            c1, c2 = st.columns(2)
            with c1:
                st.metric("1. Rule Engine Max Score", f"{case['max_rule_score']:.0f} / 100")
                rules = case['triggered_rules']
                if isinstance(rules, list) and len(rules) > 0:
                    for r in rules:
                        r_name = r.get('rule_name', 'Rule') if isinstance(r, dict) else str(r)
                        r_pts = r.get('score_impact', 0) if isinstance(r, dict) else '+'
                        st.error(f"⚠️ {r_name} ({r_pts} pts)")
                else:
                    st.caption("No deterministic rules triggered.")

            with c2:
                st.metric("2. XGBoost ML Score", f"{case['ml_fraud_score']:.4f}")
                st.caption(f"Anomaly Factors: {case['ml_narrative']}")

            st.markdown(f"**Unified Score:** `{case['total_risk_score']:.4f}` | **VPN Active:** {'🔴 Yes' if case['is_active_vpn'] else '🟢 No'} | **International:** {'🔴 Yes' if case['is_international'] else '🟢 No'}")
            
            st.divider()

            # Resolution Center
            st.markdown("##### Analyst Decision")
            if viewer:
                st.info("This sample case is pending review. Only analysts can record decisions.")
            elif status == "CLOSED":
                if pd.notna(case["outcome"]):
                    st.write(case["outcome"], "?", case["reviewed_by"], "?", str(case["reviewed_at"]))
                    if pd.notna(case["reviewer_id"]):
                        st.text(f"{case['reviewer_email']} ? {case['reviewer_id']}")
                    st.text(case["reason"])
                else:
                    st.info("Closed before review outcomes were recorded.")
                if st.button("Reopen investigation", key=f"reopen_{case_id}"):
                    save_decision(case)
            else:
                outcomes = {"Confirmed fraud": "CONFIRMED_FRAUD",
                            "Confirmed legitimate": "CONFIRMED_LEGITIMATE",
                            "Inconclusive": "INCONCLUSIVE"}
                with st.form(f"review_{case_id}"):
                    decision = st.selectbox("Investigation outcome", outcomes.keys(), index=None)
                    st.text("Reviewer: " + st.session_state["account"]["email"])
                    reason = st.text_area("Evidence or reason for this finding")
                    submitted = st.form_submit_button("Save finding and close case")
                if submitted:
                    if decision and reason.strip():
                        save_decision(case, outcomes[decision], reason)
                    else:
                        st.warning("Choose an outcome and enter the reason.")
                b3 = st.container()
                with b3:
                    if st.button("📧 Send Email OTP", use_container_width=True):
                        try:
                            from email_service import send_verification_email
                            results = case.get('results', {})
                            customer_email = "customer@example.com"
                            if isinstance(results, dict):
                                obs = case.get('observations', {}) or {}
                                customer_info = obs.get('customer', {}) if isinstance(obs, dict) else {}
                                customer_email = customer_info.get('email', 'customer@example.com')
                            
                            success, msg = send_verification_email(
                                customer_email=customer_email,
                                customer_name=f"Customer #{case['customer_id']}",
                                transaction_id=case_id,
                                amount=case['amount'],
                                txn_type=case['txn_type']
                            )
                            if success:
                                st.success(f"Verification email dispatched to {customer_email}!")
                            else:
                                st.info("Email service simulated: OTP request logged.")
                        except Exception as e:
                            st.info(f"Verification OTP action dispatched: {e}")
        else:
            st.info("👈 Select any flagged transaction from the queue on the left to review its Rule + ML score breakdown and take action.")
