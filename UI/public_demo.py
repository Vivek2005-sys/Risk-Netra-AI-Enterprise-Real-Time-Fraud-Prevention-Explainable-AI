"""Read-only payment explorer. No imports from the private analyst application."""
import json
import os
from contextlib import closing
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]


def sample_cases(status_filter):
    data = scored_payments()
    cases = data.loc[data.final_action.isin(["REVIEW", "BLOCK"])].copy()
    cases["id"] = [f"DEMO-{index:04d}" for index in cases.index]
    cases["status"] = "OPEN"
    for field in ("max_rule_score", "triggered_rules", "ml_narrative"):
        cases[field] = cases["results"].map(lambda result: result[field])
    if status_filter == "Resolved (CLOSED)":
        return cases.iloc[:0]
    return cases.sort_values("total_risk_score", ascending=False)


def sample_rules():
    rules = json.loads((ROOT / "docs/evaluation/rules.json").read_text())
    frame = pd.DataFrame(rules, columns=["rule_name", "logic", "parameters", "score_impact"])
    frame["id"] = frame.rule_name
    frame["is_active"] = True
    return frame


def sample_features():
    return pd.DataFrame([
        {"name": "last10days_txn_count", "lookback_hours": 240, "description": "Payment count"},
        {"name": "last14days_txn_count", "lookback_hours": 336, "description": "Payment count"},
        {"name": "last3days_distinct_categories_count", "lookback_hours": 72,
         "description": "Distinct merchant categories"},
    ])


@st.cache_data
def scored_payments():
    """Join the frozen version 6 replay to the bundled synthetic transactions."""
    data = ROOT / "test_data"
    samples = ["three_payer_history.csv", "three_payer_demo.csv", "live_demo_sequence.csv"]
    rows = pd.concat([pd.read_csv(data / f, parse_dates=["transaction_date"]) for f in samples])
    scores = pd.read_json(data / "demo_scores.json", convert_dates=["transaction_date"])
    frame = rows.merge(scores, on=["customer_id", "transaction_date"], validate="one_to_one")
    frame["results"] = [
        {
            "ml_fraud_score": row.ml_fraud_score,
            "max_rule_score": max(row.rules.values(), default=0),
            "final_action": row.final_action,
            "triggered_rules": [{"rule_name": name, "score_impact": impact}
                                for name, impact in row.rules.items()],
            "ml_narrative": f"XGBoost scored this sample payment at {row.ml_fraud_score:.4f}. "
                            f"{len(row.rules)} rules matched.",
        }
        for row in frame.itertuples()
    ]
    return frame.sort_values("transaction_date", ascending=False).reset_index(drop=True)


@st.cache_data(ttl=300)
def payments():
    url = os.getenv("DEMO_DATABASE_URL")
    if url:
        import psycopg2

        with closing(psycopg2.connect(url, connect_timeout=5, sslmode="require")) as conn:
            conn.set_session(readonly=True)
            with conn.cursor() as cursor:
                cursor.execute("""
                    SELECT customer_id, amount, merchant, txn_type, merchant_category,
                           is_international, transaction_date
                    FROM demo.payments ORDER BY transaction_date DESC LIMIT 1000
                """)
                return pd.DataFrame(cursor.fetchall(), columns=[c.name for c in cursor.description])
    files = ["three_payer_history.csv", "three_payer_demo.csv"]
    return pd.concat([pd.read_csv(ROOT / "test_data" / name) for name in files], ignore_index=True)


def show_history(data):
    data = data.sort_values("transaction_date")
    latest = data.groupby("customer_id").tail(1).sort_values("amount", ascending=False)
    columns = st.columns(3)
    columns[0].metric("Payments", len(data))
    columns[1].metric("Customers", len(latest))
    columns[2].metric("Total value", f"₹{data.amount.sum():,.0f}")
    st.subheader("Latest payment per customer")
    display = latest[["customer_id", "merchant", "txn_type", "amount", "is_international"]].copy()
    display.columns = ["Customer", "Merchant", "Method", "Amount (INR)", "International"]
    st.dataframe(display, hide_index=True, use_container_width=True)

    selected = st.selectbox("Explore customer history", latest.customer_id.tolist())
    history = data[data.customer_id == selected]
    last = history.iloc[-1]
    average = history.amount.iloc[:-1].mean()
    if average > 0:
        st.write(f"The latest payment of ₹{last.amount:,.0f} at {last.merchant} was "
                 f"**{last.amount / average:.2f}×** the average of the previous "
                 f"{len(history)-1} payments (₹{average:,.0f}).")
    st.line_chart(history, x="transaction_date", y="amount", color="#0D9488",
                  x_label="Payment date", y_label="Amount (INR)", height=260)
    records = history.iloc[::-1][["transaction_date", "merchant", "merchant_category", "txn_type", "amount"]]
    records.columns = ["Date", "Merchant", "Category", "Method", "Amount (INR)"]
    st.dataframe(records, hide_index=True, use_container_width=True)


def show_performance():
    report = json.loads((ROOT / "docs/evaluation/corrected_results.json").read_text())
    st.subheader("Fraud detection benchmark")
    st.caption(f"Offline evaluation across {report['test_rows']:,} transactions with "
               f"{report['test_frauds']:,} labeled frauds. This is a separate historical dataset.")
    mode = st.radio("Compare policies", ["Score ≥ 0.30", "Top 1,532 reviews"], horizontal=True)
    key = "threshold" if mode.startswith("Score") else "fixed_budget"
    rows = []
    for name in ("Rules", "XGBoost", "Naive maximum", "Hybrid"):
        result = report["policies"][name][key]
        rows.append({"Policy": name, "Caught": result["tp"], "Missed": result["fn"],
                     "False alerts": result["fp"], "Precision": f"{result['precision']:.2%}",
                     "Recall": f"{result['recall']:.2%}"})
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    st.bar_chart(pd.DataFrame(rows), x="Policy", y="Caught", color="#0D9488", height=270)
    if key == "threshold":
        st.write("Hybrid scoring caught 3 more frauds than XGBoost and raised 257 more false alerts.")
    else:
        st.write("With the same review capacity, XGBoost caught 22 more frauds than the hybrid.")


def render_demo():
    st.title("Risk Netra AI")
    st.caption("Public demo · Synthetic payments · Read-only")
    activity, performance = st.tabs(["Payment activity", "Model performance"])
    with activity:
        try:
            data = payments()
        except Exception:
            # Avoid exposing connection details through Streamlit exception pages.
            st.warning("The demo database is unavailable. Try again later.")
        else:
            if data.empty:
                st.info("No sample payments are available.")
            else:
                data["transaction_date"] = pd.to_datetime(data.transaction_date)
                show_history(data)
    with performance:
        show_performance()
