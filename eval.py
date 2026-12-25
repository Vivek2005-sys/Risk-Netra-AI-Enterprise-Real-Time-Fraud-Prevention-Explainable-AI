"""Fit a chronological benchmark model and replay four policies using frozen rules."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from dotenv import dotenv_values
import joblib
import numpy as np
import pandas as pd
import psycopg2
from psycopg2 import sql
from json_logic import jsonLogic
from sklearn.metrics import average_precision_score, confusion_matrix, roc_auc_score
from rules.hard_rules import HARD_RULE_NAMES
from xgboost import XGBClassifier
import xgboost

ROOT = Path(__file__).resolve().parent
THRESHOLD = 0.30
MODEL = ROOT / "model_training/xgb_fraud_model.pkl"
METADATA = MODEL.with_name("xgb_fraud_model_metadata.json")
DEFAULT_DB = dotenv_values(ROOT / "app" / ".env").get("DATABASE_URL") or "postgresql://localhost:5433/fraud_db"


def velocity(history, customer, timestamp, amount):
    """Replay anchored 30-minute bursts, excluding peers with the same timestamp."""
    previous = history.get(customer)
    if previous is None or (timestamp - previous[0]).total_seconds() > 1800:
        previous = (timestamp, timestamp, 0, 0.0, 0, 0.0)
    anchor, last_time, prior_count, prior_sum, peers, peer_sum = previous
    if timestamp != last_time:
        prior_count += peers
        prior_sum += peer_sum
        peers, peer_sum = 0, 0.0
    history[customer] = (anchor, timestamp, prior_count, prior_sum, peers + 1, peer_sum + amount)
    return prior_count + 1, prior_sum + amount


# Fixed historical benchmark window. PostgreSQL stores these timestamps without a timezone.
CUTOFF = "2026-07-22 10:30:42.369589"
END = "2026-10-03 13:06:48.369589"
OUTPUT = ROOT / "docs/evaluation"


def counts(labels, selected):
    tn, fp, fn, tp = confusion_matrix(labels, selected, labels=[0, 1]).ravel().tolist()
    return dict(tp=tp, fp=fp, tn=tn, fn=fn, precision=tp / max(tp + fp, 1),
                recall=tp / max(tp + fn, 1))


def compare(labels, rule, ml, hard, budget):
    override = hard | ((rule >= THRESHOLD) & (ml >= 0.15))
    hybrid = np.round(np.where(override, np.maximum(rule, ml), ml), 4)
    results = {}
    for name, scores in [("Rules", rule), ("XGBoost", ml),
                         ("Naive maximum", np.maximum(rule, ml)), ("Hybrid", hybrid)]:
        # Stable sorting preserves the SQL timestamp and transaction ID order for ties.
        ranked = np.argsort(-scores, kind="stable")
        selected = np.zeros(len(labels), dtype=bool)
        selected[ranked[:budget]] = True
        boundary = scores[ranked[budget - 1]]
        results[name] = dict(threshold=counts(labels, scores >= THRESHOLD),
                             fixed_budget=counts(labels, selected),
                             boundary_ties=int((scores == boundary).sum()),
                             selected_from_tie=int(((scores == boundary) & selected).sum()),
                             average_precision=float(average_precision_score(labels, scores)),
                             roc_auc=float(roc_auc_score(labels, scores)))
    return results


def fit_benchmark_model(db, columns):
    # Use the archived notebook's model settings with a class weight from the training window.
    frames, targets = [], []
    with db.cursor(name="fit_benchmark") as cur:
        cur.execute(sql.SQL("SELECT {}, is_fraud FROM training_features WHERE transaction_date < %s "
                            "ORDER BY transaction_date, transaction_id").format(
            sql.SQL(", ").join(map(sql.Identifier, columns))), (CUTOFF,))
        while rows := cur.fetchmany(10000):
            chunk = np.asarray(rows, dtype=np.float32)
            frames.append(chunk[:, :-1].copy())
            targets.append(chunk[:, -1].copy())
    y = np.concatenate(targets)
    if not np.isin(y, [0, 1]).all() or np.unique(y).size != 2:
        raise ValueError("Invalid training labels")
    model = XGBClassifier(n_estimators=300, max_depth=6, learning_rate=0.05, random_state=42,
                          scale_pos_weight=float((y == 0).sum() / y.sum()), subsample=0.8,
                          colsample_bytree=0.8, eval_metric="logloss", n_jobs=2)
    model.fit(np.concatenate(frames), y)
    model.save_model(OUTPUT / "holdout_model.ubj")
    return model, len(y), int(y.sum())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-rules", action="store_true",
                        help="Replace the benchmark rule snapshot with today's active rules")
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    rules_path = OUTPUT / "rules.json"
    columns = json.loads(METADATA.read_text())["feature_cols"]
    model = joblib.load(MODEL)
    fresh_batches = []
    history = {}
    labels, rule_scores, ml_batches = [], [], []
    hard_matches = []
    url = os.environ.get("DATABASE_URL", DEFAULT_DB).replace("postgresql+psycopg2:", "postgresql:")
    with psycopg2.connect(url) as db:
        db.set_session(readonly=True, isolation_level="REPEATABLE READ")
        with db.cursor() as cur:
            cur.execute("SELECT count(*) FROM training_features WHERE transaction_date <= %s", (END,))
            total = cur.fetchone()[0]
            if args.capture_rules:
                cur.execute("SELECT rule_name, logic, parameters, score_impact FROM rules "
                            "WHERE is_active ORDER BY rule_name")
                rules_path.write_text(json.dumps(cur.fetchall(), indent=2, default=float) + "\n")
            rules = json.loads(rules_path.read_text())
        print("Fitting isolated pre-cutoff model", flush=True)
        fresh, cutoff, train_frauds = fit_benchmark_model(db, columns)
        print(f"{cutoff:,} training rows; replaying {total-cutoff:,} test rows", flush=True)
        with db.cursor(name="benchmark") as cur:
            cur.execute("""SELECT tf.*, t.txn_type, t.merchant
                           FROM training_features tf LEFT JOIN transactions t ON t.id=tf.transaction_id
                           WHERE tf.transaction_date <= %s ORDER BY tf.transaction_date, tf.transaction_id""", (END,))
            processed = 0
            while rows := cur.fetchmany(10000):
                batch = pd.DataFrame.from_records(rows, columns=[col.name for col in cur.description],
                                                  coerce_float=True)
                start = min(len(batch), max(0, cutoff - processed))
                test = batch.iloc[start:]
                if len(test):
                    if test.transaction_date.min() < pd.Timestamp(CUTOFF):
                        raise ValueError("Split overlaps training window")
                    fresh_batches.append(fresh.predict_proba(test[columns].to_numpy(dtype=np.float32))[:, 1])
                    ml_batches.append(model.predict_proba(test[columns].astype(float))[:, 1])
                    if not test.is_fraud.isin([0, 1]).all():
                        raise ValueError("Missing or invalid test label")
                    labels.extend(test.is_fraud.astype(int))
                    if not rule_scores:
                        print(f"First test timestamp: {test.transaction_date.iloc[0]}", flush=True)
                for index, row in enumerate(batch.itertuples(index=False)):
                    count, amount = velocity(history, row.customer_id, row.transaction_date, row.amount)
                    if index < start:
                        continue
                    # The live rule engine does not merge ML profile fields into rule_context.
                    context = dict(amount=row.amount, merchant=row.merchant, txn_type=row.txn_type,
                                   merchant_category=row.merchant_category, hour=row.transaction_date.hour,
                                   is_active_vpn=bool(row.is_active_vpn), is_international=bool(row.is_international),
                                   txn_count_30m=count, total_amount_30m=amount)
                    maximum = 0.0
                    hard_match = False
                    for name, logic, parameters, impact in rules:
                        context["parameters"] = parameters
                        if jsonLogic(logic, context):
                            maximum = max(maximum, impact)
                            if name in HARD_RULE_NAMES:
                                hard_match = True
                    rule_scores.append(maximum)
                    hard_matches.append(hard_match)
                processed += len(batch)
    if processed != total or len(labels) != total - cutoff:
        raise ValueError("Unexpected benchmark row count")
    y = np.asarray(labels)
    ml = np.concatenate(ml_batches)
    maximum = np.asarray(rule_scores)
    rule = np.where(maximum > 1, np.minimum(maximum / 100, 1), maximum)
    hard = np.asarray(hard_matches) | (maximum >= 80)
    budget = len(y) // 200
    results = dict(train_rows=cutoff, train_frauds=train_frauds, test_rows=len(y),
                   test_frauds=int(y.sum()), cutoff=CUTOFF, end=END, threshold=THRESHOLD,
                   review_budget=budget, review_fraction=0.005, feature_columns=columns,
                   xgboost_version=xgboost.__version__, hard_rule_names=sorted(HARD_RULE_NAMES),
                   hashes={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                           for p in [MODEL, METADATA, rules_path, OUTPUT / "holdout_model.ubj"]})
    for name, scores in [("holdout", np.concatenate(fresh_batches)), ("archived", ml)]:
        results[name] = compare(y, rule, scores.astype(float), hard, budget)
    (OUTPUT / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results["holdout"], indent=2))


if __name__ == "__main__":
    main()
