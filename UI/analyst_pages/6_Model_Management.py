import streamlit as st
import os
import requests
import pandas as pd
from sqlalchemy import create_engine, text

# Page Configuration

# Custom Styling (matching clean dark theme)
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
    .status-pill {
        display: inline-block;
        font-size: 11px;
        font-weight: 600;
        padding: 3px 10px;
        border-radius: 20px;
        background: #143522;
        color: #4ade80;
        border: 1px solid #1f5333;
    }
    .ds-card {
        background: #11141c;
        border: 1px solid #232838;
        border-radius: 8px;
        padding: 14px;
        margin-bottom: 14px;
    }
    .ds-row {
        display: flex;
        justify-content: space-between;
        font-size: 13px;
        padding: 6px 0;
        border-bottom: 1px solid #1a2030;
    }
    .ds-row:last-child {
        border-bottom: none;
    }
    .ds-lbl {
        color: #cbd5e1;
    }
    .ds-val {
        font-weight: 600;
        color: #a5b4fc;
        font-family: ui-monospace, monospace;
    }
    .feat-tag {
        display: inline-block;
        background: #1a2234;
        color: #c7d2fe;
        padding: 3px 8px;
        border-radius: 4px;
        margin: 3px;
        font-size: 11px;
        font-family: ui-monospace, monospace;
    }
    .airflow-box {
        background: #131d2e;
        border: 1px solid #1e3352;
        border-radius: 8px;
        padding: 16px;
        margin-bottom: 16px;
    }
    .step-item {
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 10px 14px;
        background: #11141c;
        border: 1px solid #232838;
        border-radius: 6px;
        margin-bottom: 8px;
        font-size: 13px;
    }
    .step-num {
        width: 24px;
        height: 24px;
        border-radius: 50%;
        background: #4f46e5;
        color: white;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 11px;
        font-weight: 700;
    }
</style>
""", unsafe_allow_html=True)

st.markdown("<div class='main-header'>Model Management</div>", unsafe_allow_html=True)
st.markdown("<div class='sub-header'>Continuous dynamic retraining and pipeline orchestration for the Champion XGBoost fraud model.</div>", unsafe_allow_html=True)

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

meta = {}
if not viewer:
    engine = get_engine()
    try:
        api_url = os.getenv("API_URL", "http://api:8000")
        resp = requests.get(f"{api_url}/model_metadata", timeout=2)
        if resp.status_code == 200 and resp.json().get("data"):
            meta = resp.json()["data"]
    except (requests.RequestException, ValueError):
        pass

# Fallback to ml_features/model_metadata.json if FastAPI is remote/offline
if not meta:
    try:
        import json
        meta_path = os.path.join(os.path.dirname(__file__), "..", "..", "ml_features", "model_metadata.json")
        if os.path.exists(meta_path):
            with open(meta_path, "r") as f:
                meta = json.load(f)
    except Exception:
        pass

# Fetch Dynamic Source Counts
def get_source_metrics():
    with engine.connect() as conn:
        try:
            tx_cnt = conn.execute(text("SELECT count(*) FROM transactions;")).scalar() or 0
            live_cnt = conn.execute(text("SELECT count(*) FROM transaction_scores;")).scalar() or 0
            return int(tx_cnt), int(live_cnt)
        except Exception:
            st.error("Database counts unavailable.")
            st.stop()

if viewer:
    from public_demo import scored_payments
    live_count = len(scored_payments())
    hist_count = meta.get("total_records", 0) - meta.get("reviewed_live_records", 0)
else:
    hist_count, live_count = get_source_metrics()

col_left, col_right = st.columns([1.1, 1])

# ==================== LEFT PANEL: ACTIVE CHAMPION MODEL ====================
with col_left:
    with st.container(height=650, border=True):
        head_l, head_r = st.columns([2, 1])
        with head_l:
            st.markdown("#### Active Champion Model")
        with head_r:
            st.markdown("Version " + str(meta.get("model_version", "")) if viewer else "<div style='text-align: right;'><span class='status-pill'>● Production Active</span></div>", unsafe_allow_html=True)
        
        m1, m2, m3 = st.columns(3)
        with m1:
            st.metric("Total Records", f"{meta.get('total_records', hist_count + live_count):,}", "Historical + Live")
        with m2:
            st.metric("Fraud Examples", f"{meta.get('fraud_records', 0):,}", "Confirmed Cases")
        with m3:
            st.metric("Active Features", len(meta.get("feature_cols", [])), "Input Dimensions")
            
        st.divider()
        
        # Dynamic Data Sources Breakdown
        st.markdown("##### Training and replay" if viewer else "##### Connected Database")
        st.markdown(f"""
        <div class='ds-card'>
            <div class='ds-row'>
                <span class='ds-lbl'>📁 {"Historical training rows" if viewer else "Historical sample (<code>transactions</code> table)"}</span>
                <span class='ds-val'>{hist_count:,} records</span>
            </div>
            <div class='ds-row'>
                <span class='ds-lbl'>⚡ {"Synthetic replay" if viewer else "Scored payments (<code>transaction_scores</code> table)"}</span>
                <span class='ds-val'>{live_count:,} records</span>
            </div>
        </div>
        """, unsafe_allow_html=True)
        
        st.markdown("##### Feature Schema Vector")
        feat_cols = meta.get("feature_cols", [])
        if feat_cols:
            tags_html = "".join([f"<span class='feat-tag'>{col}</span>" for col in feat_cols])
            st.markdown(f"<div style='max-height: 200px; overflow-y: auto;'>{tags_html}</div>", unsafe_allow_html=True)
        else:
            st.caption("No dynamic feature columns loaded.")

# ==================== RIGHT PANEL: AIRFLOW ORCHESTRATION ====================
with col_right:
    with st.container(height=650, border=True):
        st.markdown("#### Automated Retraining Pipeline (Airflow)")
        
        pipeline = """
        <div class='airflow-box'>
            <div style='display: flex; justify-content: space-between; align-items: center;'>
                <div>
                    <div style='font-size: 15px; font-weight: 700; color: #93c5fd; font-family: ui-monospace, monospace;'>fraud_continuous_retraining_dag</div>
                    <div style='font-size: 12px; color: #8892b0; margin-top: 4px;'>Schedule: <b>0 0 * * 0</b> (Sunday at 00:00 IST)</div>
                </div>
                <div style='font-size: 11px; background: #0e3725; color: #4ade80; border: 1px solid #1f5333; padding: 4px 8px; border-radius: 4px; font-weight: 600;'>SCHEDULED</div>
            </div>
        """
        if not viewer:
            pipeline += """
            <div style='margin-top: 10px; font-size: 12px;'>
                <a href='http://localhost:8080' target='_blank' style='color: #818cf8; text-decoration: none; font-weight: 600;'>↗ Open Apache Airflow Webserver (port 8080)</a><br>
                <a href='http://localhost:5000' target='_blank' style='color: #38bdf8; text-decoration: none; font-weight: 600;'>↗ Open MLflow Model Registry (port 5000)</a>
            </div>
            """
        st.markdown(pipeline + "</div>", unsafe_allow_html=True)

        trained_at = meta.get("trained_at", "Unknown")
        st.markdown(f"""
        <div class='ds-card'>
            <div class='ds-row'>
                <span class='ds-lbl'>Orchestrator:</span>
                <span style='color: #f1f5f9; font-weight: 600;'>Apache Airflow</span>
            </div>
            <div class='ds-row'>
                <span class='ds-lbl'>Validation metrics:</span>
                <span style='color: #4ade80; font-weight: 600;'>ROC AUC: {meta.get('roc_auc', 'N/A')} | AP: {meta.get('pr_auc', 'N/A')}</span>
            </div>
            <div class='ds-row'>
                <span class='ds-lbl'>Last Deployed:</span>
                <span style='color: #cbd5e1;'>{trained_at}</span>
            </div>
            <div class='ds-row'>
                <span class='ds-lbl'>Model Deployment:</span>
                <span style='color: #a5b4fc; font-weight: 600;'>Zero-Downtime Hot Swap</span>
            </div>
        </div>
        """, unsafe_allow_html=True)
        
        st.markdown("##### Airflow DAG Execution Tasks")
        st.markdown("""
        <div class='step-item'>
            <div class='step-num'>1</div>
            <div style='flex: 1; color: #cbd5e1;'><b>Ingest Data:</b> Combine baseline transactions with live FastAPI scores</div>
            <span style='color: #4ade80; font-size: 11px; font-weight: 600;'>✓ Completed</span>
        </div>
        <div class='step-item'>
            <div class='step-num'>2</div>
            <div style='flex: 1; color: #cbd5e1;'><b>Compute Rolling Features:</b> Evaluate all dynamic Feature Builder windows</div>
            <span style='color: #4ade80; font-size: 11px; font-weight: 600;'>✓ Completed</span>
        </div>
        <div class='step-item'>
            <div class='step-num'>3</div>
            <div style='flex: 1; color: #cbd5e1;'><b>Fit XGBoost:</b> Temporal split with scale_pos_weight for class imbalance</div>
            <span style='color: #4ade80; font-size: 11px; font-weight: 600;'>✓ Completed</span>
        </div>
        <div class='step-item'>
            <div class='step-num'>4</div>
            <div style='flex: 1; color: #cbd5e1;'><b>Validate & Hot-Swap:</b> Deploy to FastAPI /score endpoint via RAM reload</div>
            <span style='color: #4ade80; font-size: 11px; font-weight: 600;'>✓ Completed</span>
        </div>
        """, unsafe_allow_html=True)
        
        st.info("Continuous retraining runs via the scheduled Airflow DAG. When fresh features are defined in Feature Builder, the next DAG execution automatically incorporates them.")
