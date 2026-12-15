"""Measure individual rules and their marginal contribution to the frozen hybrid."""
import hashlib
import json
import os

import joblib
import numpy as np
import pandas as pd
import psycopg2
from json_logic import jsonLogic
from xgboost import XGBClassifier

from eval import DEFAULT_DB, MODEL, OUTPUT, velocity


def decisions(scores, threshold, budget):
    queue = np.zeros(len(scores), dtype=bool)
    queue[np.argsort(-scores, kind="stable")[:budget]] = True
    return scores >= threshold, queue


def changes(before, after, y):
    before_alert, before_queue = before
    after_alert, after_queue = after
    return dict(extra_frauds=int(np.count_nonzero(y & after_alert & ~before_alert)),
                extra_false_alerts=int(np.count_nonzero(~y & after_alert & ~before_alert)),
                queue_frauds_gained=int(np.count_nonzero(y & after_queue & ~before_queue)),
                queue_frauds_displaced=int(np.count_nonzero(y & before_queue & ~after_queue)))


def replay(ref, rules, fresh, archive):
    columns = ref["feature_columns"]
    n = ref["test_rows"]
    flags = np.zeros((len(rules), n), dtype=bool)
    history = {}
    y = np.empty(n, dtype=bool)
    scores = {name: np.empty(n) for name in ("holdout", "archived")}
    url = os.environ.get("DATABASE_URL", DEFAULT_DB).replace("postgresql+psycopg2:", "postgresql:")
    with psycopg2.connect(url) as db:
        db.set_session(readonly=True, isolation_level="REPEATABLE READ")
        with db.cursor(name="velocity_history") as cur:
            cur.itersize = 20000
            cur.execute("""SELECT customer_id,transaction_date,amount FROM training_features
                           WHERE transaction_date < %s ORDER BY transaction_date,transaction_id""", (ref["cutoff"],))
            for customer, when, amount in cur:
                velocity(history, customer, when, amount)
        with db.cursor(name="rule_ablation") as cur:
            cur.execute("""SELECT tf.*, t.txn_type, t.merchant FROM training_features tf
                           LEFT JOIN transactions t ON t.id=tf.transaction_id
                           WHERE tf.transaction_date BETWEEN %s AND %s
                           ORDER BY tf.transaction_date, tf.transaction_id""", (ref["cutoff"], ref["end"]))
            offset = 0
            while rows := cur.fetchmany(10000):
                batch = pd.DataFrame.from_records(rows, columns=[c.name for c in cur.description], coerce_float=True)
                part = slice(offset, offset + len(rows))
                if not batch.is_fraud.isin([0, 1]).all():
                    raise ValueError("Invalid labels")
                y[part] = batch.is_fraud
                scores["holdout"][part] = fresh.predict_proba(batch[columns].to_numpy(dtype=np.float32))[:, 1]
                scores["archived"][part] = archive.predict_proba(batch[columns].astype(float))[:, 1]
                for i, row in enumerate(batch.itertuples(index=False), offset):
                    count, total = velocity(history, row.customer_id, row.transaction_date, row.amount)
                    ctx = dict(amount=row.amount, merchant=row.merchant, txn_type=row.txn_type,
                               merchant_category=row.merchant_category, hour=row.transaction_date.hour,
                               is_active_vpn=bool(row.is_active_vpn), is_international=bool(row.is_international),
                               txn_count_30m=count, total_amount_30m=total)
                    for j, (_, logic, params, _) in enumerate(rules):
                        ctx["parameters"] = params
                        flags[j, i] = bool(jsonLogic(logic, ctx))
                offset += len(rows)
    if offset != n or int(y.sum()) != ref["test_frauds"]:
        raise ValueError("Holdout membership counts changed")
    return flags, y, scores


def measure(ref, rules, flags, y, ml, model_name):
    threshold, budget = ref["threshold"], ref["review_budget"]
    def hybrid(indices):
        maximum = np.zeros(len(y))
        hard = np.zeros(len(y), dtype=bool)
        for j in indices:
            name, _, _, impact = rules[j]
            maximum = np.maximum(maximum, flags[j] * impact)
            if name in ref["hard_rule_names"]:
                hard |= flags[j]
        rule = np.where(maximum > 1, np.minimum(maximum / 100, 1), maximum)
        override = hard | (maximum >= 80) | ((rule >= threshold) & (ml >= 0.15))
        return decisions(np.round(np.where(override, np.maximum(rule, ml), ml), 4), threshold, budget)

    indices = list(range(len(rules)))
    rounded = hybrid([])
    full = hybrid(indices)
    raw = decisions(ml, threshold, budget)
    for key, (alerts, queue) in [("XGBoost", raw), ("Hybrid", full)]:
        expected = ref[model_name][key]
        for mode, selected in [("threshold", alerts), ("fixed_budget", queue)]:
            assert int(y[selected].sum()) == expected[mode]["tp"]
            assert int((~y[selected]).sum()) == expected[mode]["fp"]
    data = []
    for j, (name, _, _, _) in enumerate(rules):
        without = hybrid([k for k in indices if k != j])
        data.append(dict(rule=name, matches=int(flags[j].sum()), fraud_matches=int(y[flags[j]].sum()),
                         alone=changes(rounded, hybrid([j]), y), marginal=changes(without, full, y)))
    return dict(rounding_only=changes(raw, rounded, y), all_rules=changes(rounded, full, y), rules=data)


def main():
    ref = json.loads((OUTPUT / "results.json").read_text())
    files = [MODEL, OUTPUT / "rules.json", OUTPUT / "holdout_model.ubj"]
    for path in files:
        if hashlib.sha256(path.read_bytes()).hexdigest() != ref["hashes"][path.name]:
            raise ValueError(f"Artifact changed: {path.name}")
    rules = json.loads(files[1].read_text())
    fresh = XGBClassifier()
    fresh.load_model(files[2])
    flags, y, scores = replay(ref, rules, fresh, joblib.load(MODEL))
    report = {name: measure(ref, rules, flags, y, ml, name) for name, ml in scores.items()}
    (OUTPUT / "rule_ablation.json").write_text(json.dumps(report, indent=2) + "\n")
    for row in report["holdout"]["rules"]:
        print(row["rule"], row["matches"], row["fraud_matches"], row["alone"], row["marginal"])
    print("Rounding and full policy:", report["holdout"]["rounding_only"], report["holdout"]["all_rules"])


if __name__ == "__main__":
    main()
