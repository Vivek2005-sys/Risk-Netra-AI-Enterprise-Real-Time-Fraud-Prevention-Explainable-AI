import os
import streamlit as st

# Configure the page settings globally for the whole app
st.set_page_config(
    page_title="Risk Netra AI",
    page_icon="🛡️",
    layout="wide"
)

if os.getenv("RISK_NETRA_MODE") == "demo":
    from public_demo import render_demo

    st.navigation([st.Page(render_demo, title="Risk Netra AI")], position="hidden").run()
    st.stop()

from dashboard_auth import login_page

if not st.session_state.get("account"):
    st.navigation([st.Page(login_page, title="Sign in", default=True)], position="hidden").run()
    st.stop()

with st.sidebar:
    st.text(st.session_state["account"]["name"])
    st.caption(st.session_state["account"]["email"])
    if st.button("Sign out"):
        st.session_state.clear()
        st.rerun()

# Keep private pages outside Streamlit automatic page discovery.
dashboard_page = st.Page(
    "analyst_pages/1_Live_Dashboard.py",
    title="Live Dashboard",
    icon="📋",
    default=True  # This makes it the first screen you see!
)

history_page = st.Page(
    "analyst_pages/2_Customer_History.py",
    title="Customer History",
    icon="🔍"
)

case_page = st.Page(
    "analyst_pages/3_Case_Management.py",
    title="Investigation Desk",
    icon="🚨"
)

rules_page = st.Page(
    "analyst_pages/4_Rule_Configurator.py",
    title="Rules",
    icon="⚡"
)

artifacts_page = st.Page(
    "analyst_pages/5_Artifact_Builder.py",
    title="Feature Builder",
    icon="🧮"
)

models_page = st.Page(
    "analyst_pages/6_Model_Management.py",
    title="Model Management",
    icon="🧠"
)

# Create the navigation menu
if st.session_state["account"].get("is_analyst"):
    pages = [dashboard_page, history_page, case_page, rules_page, artifacts_page, models_page]
else:
    from public_demo import show_performance

    st.sidebar.caption("Read-only access to synthetic payments")
    pages = [dashboard_page, history_page, st.Page(show_performance, title="Model Performance")]
pg = st.navigation(pages)

# Run the selected page
pg.run()
