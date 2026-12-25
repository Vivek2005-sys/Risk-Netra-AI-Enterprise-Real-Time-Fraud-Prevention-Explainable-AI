import streamlit as st
import pandas as pd
from sqlalchemy import create_engine, text
import os
import uuid

# Page Configuration

# Custom Styling (matching our clean, dark theme)
st.markdown("""
<style>
    .stApp {
        background-color: #0e1117;
        color: #F0F6FC;
    }
    .main-header {
        font-size: 24px;
        font-weight: 700;
        margin-bottom: 4px;
        color: #fff;
    }
    .sub-header {
        font-size: 13px;
        color: #8b949e;
        margin-bottom: 24px;
    }
    .feature-card {
        background-color: #161b22;
        border: 1px solid #30363d;
        border-radius: 8px;
        padding: 12px 14px;
        margin-bottom: 10px;
    }
    .feature-name {
        font-size: 14px;
        font-weight: 600;
        color: #a5b4fc;
        font-family: ui-monospace, monospace;
    }
    .feature-meta {
        font-size: 12px;
        color: #8b949e;
        margin-top: 4px;
    }
    .preview-box {
        background-color: #11141c;
        border: 1px solid #2a3142;
        border-radius: 8px;
        padding: 16px;
        margin: 16px 0;
    }
    .preview-title {
        font-size: 11px;
        font-weight: 700;
        color: #64748b;
        text-transform: uppercase;
        letter-spacing: 0.5px;
        margin-bottom: 8px;
    }
    .preview-var {
        font-size: 18px;
        font-weight: 700;
        color: #a5b4fc;
        font-family: ui-monospace, monospace;
    }
    .preview-desc {
        font-size: 12px;
        color: #94a3b8;
        margin-top: 6px;
    }
    div[data-testid="stButton"] button {
        background-color: #4f46e5 !important;
        color: white !important;
        border: none !important;
        font-weight: 600 !important;
        border-radius: 6px !important;
    }
    div[data-testid="stButton"] button:hover {
        background-color: #4338ca !important;
    }
</style>
""", unsafe_allow_html=True)

st.markdown("<div class='main-header'>Feature Builder</div>", unsafe_allow_html=True)
st.markdown("<div class='sub-header'>Create custom time-window aggregations across customer transaction history for ML model training and scoring.</div>", unsafe_allow_html=True)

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


# Fetch Defined Features
def get_features():
    with engine.connect() as conn:
        try:
            return pd.read_sql("SELECT * FROM artifacts ORDER BY created_at DESC", conn)
        except Exception:
            return pd.DataFrame()

if viewer:
    from public_demo import sample_features
    df_features = sample_features()
else:
    engine = get_engine()
    df_features = get_features()

col_left, col_right = st.columns([1, 1.6])

# ==================== LEFT PANEL: DEFINED FEATURES ====================
with col_left:
    with st.container(height=650, border=True):
        st.markdown("#### Defined Features")
        
        # Hardcoded default model features
        core_features = [
            {"name": "last7days_txn_count", "desc": "Count · Transaction Count · Last 7 Days"},
            {"name": "last7days_amount_avg", "desc": "Average · Transaction Amount · Last 7 Days"},
            {"name": "last7days_amount_sum", "desc": "Sum · Transaction Amount · Last 7 Days"},
            {"name": "last30days_txn_count", "desc": "Count · Transaction Count · Last 30 Days"},
            {"name": "last30days_amount_avg", "desc": "Average · Transaction Amount · Last 30 Days"},
            {"name": "last30days_amount_sum", "desc": "Sum · Transaction Amount · Last 30 Days"},
            {"name": "last90days_txn_count", "desc": "Count · Transaction Count · Last 90 Days"},
            {"name": "last90days_amount_avg", "desc": "Average · Transaction Amount · Last 90 Days"}
        ]
        
        # Display custom defined features first
        if not df_features.empty:
            for idx, row in df_features.iterrows():
                days_label = int(row['lookback_hours'] / 24.0) if row['lookback_hours'] >= 24 else f"{row['lookback_hours']}h"
                c1, c2 = st.columns([3, 1])
                with c1:
                    st.markdown(f"**`{row['name']}`**")
                    st.caption(f"{row['description'] or row['aggregation']} (Last {days_label} days)")
                if not viewer:
                    with c2:
                        with st.popover("Delete"):
                            st.write("Delete this feature?")
                            if st.button("Confirm", key=f"del_{row['id']}", type="primary"):
                                try:
                                    with engine.begin() as conn:
                                        conn.execute(text("DELETE FROM artifacts WHERE id = :id"), {"id": row['id']})
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Error: {e}")
                st.divider()
        
        # Display Core Features
        st.caption("CORE BASELINE FEATURES")
        for cf in core_features:
            st.markdown(f"**`{cf['name']}`**")
            st.caption(cf['desc'])
            st.divider()

# ==================== RIGHT PANEL: DEFINE NEW FEATURE ====================
with col_right:
    with st.container(height=650, border=True):
        st.markdown("#### Feature preview" if viewer else "#### Define New Feature")
        
        metric_map = {
            "Transaction Amount": {
                "metric_key": "amount",
                "aggs": ["Average", "Sum", "Maximum", "Minimum", "Standard Deviation"],
                "agg_keys": {"Average": "avg", "Sum": "sum", "Maximum": "max", "Minimum": "min", "Standard Deviation": "std"}
            },
            "Transaction Count": {
                "metric_key": "txn_count",
                "aggs": ["Count"],
                "agg_keys": {"Count": "count"}
            },
            "Distinct Merchants": {
                "metric_key": "distinct_merchants",
                "aggs": ["Distinct Count"],
                "agg_keys": {"Distinct Count": "count"}
            },
            "Distinct Merchant Categories": {
                "metric_key": "distinct_categories",
                "aggs": ["Distinct Count"],
                "agg_keys": {"Distinct Count": "count"}
            },
            "VPN Transactions": {
                "metric_key": "vpn_txn",
                "aggs": ["Count"],
                "agg_keys": {"Count": "count"}
            },
            "International Transactions": {
                "metric_key": "international_txn",
                "aggs": ["Count"],
                "agg_keys": {"Count": "count"}
            }
        }
        
        c1, c2, c3 = st.columns([1, 1.4, 1.2])
        with c1:
            days = st.number_input("Time Window (Days)", min_value=1, max_value=365, value=10, step=1, disabled=viewer)
        with c2:
            selected_metric_label = st.selectbox("Target Metric", list(metric_map.keys()), index=1 if viewer else 0, disabled=viewer)
        
        metric_cfg = metric_map[selected_metric_label]
        with c3:
            selected_agg = st.selectbox(
                "Aggregation",
                metric_cfg["aggs"],
                disabled=viewer or len(metric_cfg["aggs"]) == 1
            )
        
        # Build dynamic variable name and description
        agg_key = metric_cfg["agg_keys"][selected_agg]
        metric_key = metric_cfg["metric_key"]
        
        if metric_key == "amount":
            var_name = f"last{days}days_amount_{agg_key}"
            desc = f"{selected_agg} of transaction amount over the last {days} days for each customer."
        elif metric_key == "txn_count":
            var_name = f"last{days}days_txn_count"
            desc = f"Total number of transactions over the last {days} days for each customer."
        elif metric_key == "distinct_merchants":
            var_name = f"last{days}days_distinct_merchants_count"
            desc = f"Number of distinct merchants visited over the last {days} days for each customer."
        elif metric_key == "distinct_categories":
            var_name = f"last{days}days_distinct_categories_count"
            desc = f"Number of distinct merchant categories transacted in over the last {days} days for each customer."
        elif metric_key == "vpn_txn":
            var_name = f"last{days}days_vpn_txn_count"
            desc = f"Number of transactions with active VPN over the last {days} days for each customer."
        elif metric_key == "international_txn":
            var_name = f"last{days}days_international_txn_count"
            desc = f"Number of international cross-border transactions over the last {days} days for each customer."

        st.markdown(f"""
        <div class='preview-box'>
            <div class='preview-title'>Generated Feature Name</div>
            <div class='preview-var'>{var_name}</div>
            <div class='preview-desc'>{desc}</div>
        </div>
        """, unsafe_allow_html=True)
        
        st.info("Features defined here are automatically evaluated in `ml_features/observations.py` during live scoring and included when retraining continuous XGBoost models.")
        
        if not viewer and st.button("Save Feature", type="primary", use_container_width=True):
            try:
                new_id = str(uuid.uuid4())
                lookback_hours = float(days * 24.0)
                db_agg = "COUNT" if agg_key == "count" else agg_key.upper()
                
                with engine.begin() as conn:
                    query = text("""
                        INSERT INTO artifacts (id, name, description, lookback_hours, aggregation)
                        VALUES (:id, :name, :description, :lookback_hours, :aggregation)
                    """)
                    conn.execute(query, {
                        "id": new_id,
                        "name": var_name,
                        "description": desc,
                        "lookback_hours": lookback_hours,
                        "aggregation": db_agg
                    })
                st.success(f"Feature `{var_name}` successfully created and active in the system!")
                st.rerun()
            except Exception as e:
                st.error(f"Failed to create feature (it may already exist): {e}")
