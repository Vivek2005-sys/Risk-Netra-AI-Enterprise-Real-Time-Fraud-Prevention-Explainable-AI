import streamlit as st
import pandas as pd
from sqlalchemy import create_engine, text
import os
import plotly.express as px

# Enterprise Dark Theme
st.markdown("""
<style>
    .stApp {
        background-color: #0e1117;
        color: #E2E8F0;
    }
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

# Session state to track active subview: "overview" | "customer_details" | "transaction_details"
if "history_view" not in st.session_state:
    st.session_state["history_view"] = "overview"

def get_db_url():
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    if "DATABASE_URL" in st.secrets:
        return st.secrets["DATABASE_URL"]
    raise RuntimeError("Configure DATABASE_URL for the analyst dashboard.")

@st.cache_resource
def get_engine():
    return create_engine(get_db_url())

viewer = not st.session_state["account"].get("is_analyst")

# Active customer IDs list
@st.cache_data(ttl=60)
def get_sample_customer_ids():
    try:
        with engine.connect() as conn:
            df_ids = pd.read_sql("SELECT DISTINCT customer_id FROM transaction_scores ORDER BY customer_id LIMIT 100", conn)
            return [str(cid) for cid in df_ids['customer_id'].tolist()]
    except Exception:
        return ["2001", "6028", "3002", "6012", "3001", "1000"]

if viewer:
    from public_demo import scored_payments
    sample = scored_payments()
    suggested_ids = sample.customer_id.astype(str).unique().tolist()
else:
    engine = get_engine()
    suggested_ids = get_sample_customer_ids()
default_val = suggested_ids[0] if suggested_ids else "2001"

# Top Navigation Bar with Back button if on subpage
header_l, header_r = st.columns([2.5, 1.5])
with header_l:
    if st.session_state["history_view"] != "overview":
        if st.button("⬅ Back to Customer Overview"):
            st.session_state["history_view"] = "overview"
            st.rerun()
    st.title("👤 Customer History")
    st.caption("Inspect customer identity details and historical transaction timeline")

with header_r:
    st.write("")
    if viewer:
        customer_id_query = st.selectbox("Sample customer ID", suggested_ids)
    else:
        customer_id_query = st.text_input("🔍 Search Customer ID", value=default_val, placeholder="e.g. 2001 or 6004")

if customer_id_query:
    clean_id = customer_id_query.strip().lstrip("C").lstrip("#")
    
    if not clean_id.isascii() or not clean_id.isdigit() or len(clean_id) > 10 or int(clean_id) > 2147483647:
        st.warning("Enter a numeric customer ID.")
        st.stop()
    params = {"customer_id": int(clean_id)}

    if viewer:
        df_txns = sample[sample.customer_id == int(clean_id)].copy()
        customer_profile = {"first_name": "Demo", "last_name": clean_id}
    else:
        # 1. Fetch Customer Profile (Name, Email, Phone, Date of Birth)
        customer_profile = None
        try:
            with engine.connect() as conn:
                query_cust = text("""
                    SELECT id, first_name, last_name, email, phone_number, date_of_birth
                    FROM customers WHERE id = :customer_id
                """)
                df_cust = pd.read_sql(query_cust, conn, params=params)
                if not df_cust.empty:
                    customer_profile = df_cust.iloc[0].to_dict()
        except Exception:
            customer_profile = None

        # 2. Fetch Customer Historical Transactions
        query_txns = """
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
            WHERE customer_id = :customer_id
            ORDER BY transaction_date DESC;
        """

        try:
            with engine.connect() as conn:
                df_txns = pd.read_sql(text(query_txns), conn, params=params)
        except Exception as e:
            df_txns = pd.DataFrame()

    if not df_txns.empty:
        df_txns['final_action'] = df_txns['results'].apply(lambda x: x.get('final_action', 'UNKNOWN') if isinstance(x, dict) else 'UNKNOWN')

    # =========================================================================
    # VIEW 1: DEDICATED CUSTOMER DETAILS SUBPAGE (Full Screen Table)
    # =========================================================================
    if st.session_state["history_view"] == "customer_details":
        st.markdown(f"### 📋 Customer Profile Dossier (Customer #{clean_id})")
        
        if customer_profile:
            full_name = f"{customer_profile.get('first_name', '')} {customer_profile.get('last_name', '')}".strip() or "N/A"
            
            profile_data = [
                {"Attribute": "Customer ID", "Value": str(customer_profile.get('id', 'N/A'))},
                {"Attribute": "Customer Name", "Value": full_name},
                {"Attribute": "Email Address", "Value": str(customer_profile.get('email', 'N/A'))},
                {"Attribute": "Phone Number", "Value": str(customer_profile.get('phone_number', 'N/A'))},
                {"Attribute": "Date of Birth", "Value": str(customer_profile.get('date_of_birth', 'N/A'))}
            ]
            df_table = pd.DataFrame(profile_data)
            
            with st.container(border=True):
                st.dataframe(
                    df_table,
                    use_container_width=True,
                    hide_index=True,
                    height=260,
                    column_config={
                        "Attribute": st.column_config.TextColumn("Attribute", width="medium"),
                        "Value": st.column_config.TextColumn("Registered Detail", width="large")
                    }
                )
        else:
            st.warning(f"No profile details found in database for Customer ID: #{clean_id}")

    # =========================================================================
    # VIEW 2: DEDICATED TRANSACTION DETAILS SUBPAGE (Full Screen Table)
    # =========================================================================
    elif st.session_state["history_view"] == "transaction_details":
        st.markdown(f"### 💳 Complete Historical Transactions (Customer #{clean_id})")
        
        if not df_txns.empty:
            with st.container(border=True):
                st.dataframe(
                    df_txns[[
                        "transaction_date", "amount", "txn_type", "merchant_category", "total_risk_score", "final_action"
                    ]],
                    use_container_width=True,
                    hide_index=True,
                    height=580,
                    column_config={
                        "transaction_date": st.column_config.DatetimeColumn("Timestamp", format="YYYY-MM-DD HH:mm"),
                        "amount": st.column_config.NumberColumn("Amount", format="₹%.2f"),
                        "txn_type": "Channel",
                        "merchant_category": "Category",
                        "total_risk_score": st.column_config.ProgressColumn("Risk Score", min_value=0.0, max_value=1.0, format="%.2f"),
                        "final_action": "Verdict"
                    }
                )
        else:
            st.info("No transaction history recorded for this customer.")

    # =========================================================================
    # VIEW 3: MAIN OVERVIEW PAGE
    # =========================================================================
    else:
        # Two Action Buttons to navigate to the respective full pages
        b1, b2, _ = st.columns([1.2, 1.4, 2])
        with b1:
            if st.button("👤 View Customer Details ➔", use_container_width=True):
                st.session_state["history_view"] = "customer_details"
                st.rerun()
        with b2:
            if st.button("💳 View All Transaction Details ➔", use_container_width=True):
                st.session_state["history_view"] = "transaction_details"
                st.rerun()

        st.write("")

        # Summary KPI Strip
        if not df_txns.empty:
            total_count = len(df_txns)
            blocked_count = len(df_txns[df_txns['final_action'] == 'BLOCK'])
            review_count = len(df_txns[df_txns['final_action'] == 'REVIEW'])
            total_spend = df_txns['amount'].sum()
            avg_spend = df_txns['amount'].mean()

            k1, k2, k3, k4 = st.columns(4)
            with k1:
                st.metric("Total Transactions", f"{total_count:,}")
            with k2:
                st.metric("Total Spend", f"₹{total_spend:,.2f}", delta=f"Avg ₹{avg_spend:,.0f}/txn")
            with k3:
                st.metric("Blocked Events", f"{blocked_count}", delta="High Risk" if blocked_count > 0 else "Clean", delta_color="inverse")
            with k4:
                st.metric("Review Alerts", f"{review_count}", delta="Flagged" if review_count > 0 else "None", delta_color="inverse")

            st.write("")

            # Recent History & Timeline Chart
            col_table, col_chart = st.columns([1.8, 1.2])

            with col_table:
                with st.container(height=520, border=True):
                    st.markdown(f"#### Recent Transactions Stream ({total_count})")
                    
                    st.dataframe(
                        df_txns[[
                            "transaction_date", "txn_type", "merchant_category", "amount", "total_risk_score", "final_action"
                        ]],
                        use_container_width=True,
                        hide_index=True,
                        height=440,
                        column_config={
                            "transaction_date": st.column_config.DatetimeColumn("Timestamp", format="YYYY-MM-DD HH:mm"),
                            "txn_type": st.column_config.TextColumn("Channel", width="small"),
                            "merchant_category": st.column_config.TextColumn("Category", width="small"),
                            "amount": st.column_config.NumberColumn("Amount", format="₹%.0f", width="small"),
                            "total_risk_score": st.column_config.ProgressColumn("Risk Score", min_value=0.0, max_value=1.0, format="%.2f", width="medium"),
                            "final_action": st.column_config.TextColumn("Verdict", width="small")
                        }
                    )

            with col_chart:
                with st.container(height=520, border=True):
                    st.markdown("#### Risk Trajectory Over Time")
                    
                    df_chronological = df_txns.sort_values(by="transaction_date", ascending=True)
                    
                    fig = px.line(
                        df_chronological, 
                        x="transaction_date", 
                        y="total_risk_score", 
                        markers=True,
                        template="plotly_dark",
                        color_discrete_sequence=["#38bdf8"],
                        hover_data=["amount", "txn_type", "final_action"]
                    )
                    
                    alerts = df_chronological[df_chronological['final_action'].isin(['BLOCK', 'REVIEW'])]
                    if not alerts.empty:
                        fig.add_scatter(
                            x=alerts['transaction_date'],
                            y=alerts['total_risk_score'],
                            mode='markers',
                            marker=dict(color='#f43f5e', size=10, symbol='diamond'),
                            name='Alerts (Review/Block)'
                        )
                        
                    fig.update_layout(
                        paper_bgcolor='rgba(0,0,0,0)',
                        plot_bgcolor='rgba(0,0,0,0)',
                        xaxis_title="Timeline",
                        yaxis_title="Risk Score (0 - 1.0)",
                        margin=dict(l=0, r=0, t=20, b=0),
                        showlegend=True,
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                    )
                    
                    st.plotly_chart(fig, use_container_width=True)

        else:
            st.info(f"No transaction records found for Customer ID `{clean_id}`.")
else:
    st.info("👆 Enter a Customer ID in the search bar above to inspect their profile and history.")
