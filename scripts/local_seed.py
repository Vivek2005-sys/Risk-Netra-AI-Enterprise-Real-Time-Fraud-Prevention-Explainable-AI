"""Initialize the isolated engineer stack once per database volume."""
import csv
import json
from datetime import datetime
from pathlib import Path

from sqlalchemy import text

from app import models
from app.database import engine
from scripts.generate_data import generate_customers
from scripts.generate_transaction import generate_transactions


def seed(conn):
    conn.execute(text("SELECT pg_advisory_xact_lock(70439821)"))
    models.Base.metadata.create_all(conn)
    for file in ("auth_schema.sql", "review_schema.sql"):
        conn.exec_driver_sql((Path("UI") / file).read_text(encoding="utf8"))
    conn.execute(text("CREATE TABLE IF NOT EXISTS local_setup (version integer PRIMARY KEY)"))
    if conn.scalar(text("SELECT 1 FROM local_setup WHERE version=2")):
        return
    if conn.scalar(text("SELECT EXISTS (SELECT 1 FROM customers)")):
        raise RuntimeError("Existing data preserved. Run docker compose -p risk-netra-full -f local.yml up -d --build for a separate full installation.")

    rules = json.loads(Path("docs/evaluation/rules.json").read_text())
    conn.execute(models.Rule.__table__.insert(), [
        dict(rule_name=name, logic=logic, parameters=params, score_impact=impact)
        for name, logic, params, impact in rules
    ])
    for days, metric in [(10, "txn_count"), (14, "txn_count"), (3, "distinct_categories_count")]:
        conn.execute(models.Artifact.__table__.insert().values(
            name=f"last{days}days_{metric}", aggregation="COUNT", lookback_hours=days * 24,
            description=metric.replace("_", " ").capitalize()))

    generate_customers(conn)
    generate_transactions(conn)
    data = Path("test_data")
    scores = {(r["customer_id"], r["transaction_date"]): r
              for r in json.loads((data / "demo_scores.json").read_text())}
    customers = set()
    for filename in ("three_payer_history.csv", "three_payer_demo.csv", "live_demo_sequence.csv"):
        with (data / filename).open(encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream):
                customer = int(row["customer_id"])
                if customer not in customers:
                    conn.execute(models.Customer.__table__.insert().values(
                        id=customer, first_name="Demo", last_name=str(customer),
                        email=f"demo{customer}@example.invalid"))
                    customers.add(customer)
                when = datetime.fromisoformat(row["transaction_date"])
                score = scores[customer, when.isoformat()]
                rules_hit = score["rules"]
                results = dict(final_action=score["final_action"], ml_fraud_score=score["ml_fraud_score"],
                               max_rule_score=max(rules_hit.values(), default=0),
                               triggered_rules=[dict(rule_name=k, score_impact=v) for k, v in rules_hit.items()],
                               ml_narrative="Synthetic payment replay scored with XGBoost version 6.")
                conn.execute(models.TransactionScore.__table__.insert().values(
                    customer_id=customer, amount=float(row["amount"]), merchant=row["merchant"],
                    merchant_category=row["merchant_category"], transaction_date=when, txn_type=row["txn_type"],
                    is_active_vpn=row["is_active_vpn"].lower() == "true",
                    is_international=row["is_international"].lower() == "true",
                    results=results, final_score=score["total_risk_score"]))
    conn.execute(text("SELECT setval(pg_get_serial_sequence('customers','id'), max(id)) FROM customers"))
    conn.execute(text("INSERT INTO local_setup VALUES (2)"))


if __name__ == "__main__":
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        if not connection.scalar(text("SELECT 1 FROM pg_database WHERE datname='airflow_db'")):
            connection.exec_driver_sql("CREATE DATABASE airflow_db")
    with engine.begin() as connection:
        seed(connection)
        needs_features = connection.scalar(text("SELECT to_regclass('features') IS NULL"))
    if needs_features:
        from app.compute_features import compute_and_save_features

        compute_and_save_features()
    sample = Path("ml_features/sample data/sample-10k-trxn.csv")
    if not sample.exists():
        sample.parent.mkdir(exist_ok=True)
        temporary = sample.with_suffix(".tmp")
        with engine.connect() as connection, connection.connection.cursor() as cursor:
            with temporary.open("w", encoding="utf8", newline="") as stream:
                cursor.copy_expert("""
                    COPY (SELECT id AS transaction_id, customer_id, amount, merchant, merchant_category,
                                 txn_type, transaction_date, is_active_vpn, is_international
                          FROM transactions ORDER BY transaction_date LIMIT 10000)
                    TO STDOUT WITH CSV HEADER
                """, stream)
        temporary.replace(sample)
