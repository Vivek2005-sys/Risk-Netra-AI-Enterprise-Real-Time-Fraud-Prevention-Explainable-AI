"""Evaluate the corrected features, frozen rule definitions, and full-precision review queue."""
import hashlib
import json
import os
from collections import defaultdict, deque
from datetime import timedelta

import numpy as np
import pandas as pd
import psycopg2
from psycopg2 import sql
from xgboost import XGBClassifier

from eval import DEFAULT_DB, OUTPUT, ROOT, counts, velocity
from json_logic import jsonLogic
from rules.rule_engine import profile_rule_inputs
from rules.hard_rules import combine_scores
from docs.evaluation.compare_rules import decisions


def evaluate(db, ref, columns, rules):
    start, end = ref["cutoff"], ref["end"]
    fields = sql.SQL(",").join(map(sql.Identifier, columns))
    parts, labels = [], []
    with db.cursor(name="fit_corrected") as cur:
        cur.execute(sql.SQL("""SELECT {}, is_fraud FROM features WHERE transaction_score_id IS NULL
            AND transaction_date < %s AND is_fraud IN (0,1)
            ORDER BY transaction_date, customer_id, amount, merchant, merchant_category,
                     is_active_vpn, is_international, is_fraud""").format(fields), (start,))
        while rows := cur.fetchmany(10000):
            data = np.asarray(rows, dtype=np.float32)
            parts.append(data[:, :-1].copy())
            labels.append(data[:, -1].copy())
    ytrain = np.concatenate(labels)
    # Match the previous holdout model's hyperparameters to keep the comparison interpretable.
    model = XGBClassifier(n_estimators=300, max_depth=6, learning_rate=0.05, subsample=0.8,
                          colsample_bytree=0.8, random_state=42, eval_metric="logloss", n_jobs=2,
                          scale_pos_weight=(ytrain == 0).sum() / ytrain.sum())
    model.fit(np.concatenate(parts), ytrain)
    del parts, labels
    print("Candidate fitted; replaying chronological holdout", flush=True)
    raw = defaultdict(deque)
    with db.cursor(name="raw_test_ids") as cur:
        cur.execute("""SELECT customer_id,transaction_date,amount,merchant,merchant_category,
                       is_active_vpn,is_international,is_fraud,id,txn_type FROM transactions
                       WHERE transaction_date BETWEEN %s AND %s AND is_fraud IN (0,1) ORDER BY id""",(start,end))
        for row in cur:
            raw[row[:8]].append(row[8:])
    history, hours = {}, defaultdict(deque)
    with db.cursor(name="warm_velocity") as cur:
        cur.execute("""SELECT customer_id,transaction_date,amount FROM features
                       WHERE transaction_date < %s ORDER BY transaction_date,customer_id,amount""",(start,))
        for customer, when, amount in cur:
            velocity(history, customer, when, amount)
            q = hours[customer]
            while q and q[0] < when - timedelta(hours=1):
                q.popleft()
            q.append(when)
    unmatched_features = 0
    ids, times, ys, predictions, flags = [], [], [], [], []
    with db.cursor(name="test_corrected") as cur:
        cur.execute("""SELECT * FROM features WHERE transaction_date BETWEEN %s AND %s
                       ORDER BY transaction_date,customer_id,amount,merchant""",(start,end))
        while rows := cur.fetchmany(10000):
            batch = pd.DataFrame.from_records(rows,columns=[c.name for c in cur.description])
            eligible = batch.transaction_score_id.isna() & batch.is_fraud.isin([0,1])
            if eligible.any():
                batch_scores = iter(model.predict_proba(batch.loc[eligible,columns].to_numpy(dtype=np.float32))[:,1])
            for row, include in zip(batch.itertuples(index=False), eligible):
                when = row.transaction_date.to_pydatetime()
                cust = row.customer_id
                count, amount = velocity(history,cust,when,row.amount)
                q = hours[cust]
                while q and q[0] < when - timedelta(hours=1):
                    q.popleft()
                one_hour = 1 + len(q) - q.count(when)
                q.append(when)
                if not include:
                    continue
                key = (cust,when,row.amount,row.merchant,row.merchant_category,bool(row.is_active_vpn),
                       bool(row.is_international),int(row.is_fraud))
                score = next(batch_scores)
                if not raw[key]:
                    unmatched_features += 1
                    continue
                predictions.append(score)
                tid, typ = raw[key].popleft()
                ctx = dict(amount=row.amount, merchant=row.merchant, txn_type=typ, merchant_category=row.merchant_category,
                           hour=when.hour, is_active_vpn=bool(row.is_active_vpn), is_international=bool(row.is_international),
                           txn_count_30m=count, total_amount_30m=amount)
                snapshot = row._asdict()
                snapshot["txn_count_1hr"] = one_hour
                ctx.update(profile_rule_inputs(snapshot))
                flags.append([bool(jsonLogic(logic,dict(ctx,parameters=params))) for _,logic,params,_ in rules])
                ids.append(tid)
                times.append(when)
                ys.append(int(row.is_fraud))
    if len(set(ids)) != len(ids) or len(ids) < 0.99 * (len(ids) + unmatched_features):
        raise ValueError("Holdout membership differs from raw transactions")
    order = np.lexsort((ids,times))
    y, ml, matched = np.asarray(ys)[order], np.asarray(predictions,dtype=float)[order], np.asarray(flags)[order]
    hard = set(ref["hard_rule_names"])
    impacts = np.asarray([r[3] for r in rules])
    budget, threshold = ref["review_budget"], ref["threshold"]
    maximum = np.max(matched * impacts,axis=1)
    strength = np.where(maximum > 1,np.minimum(maximum/100,1),maximum)
    def hybrid(mask):
        peak = np.max(mask * impacts,axis=1)
        hard_matches = mask[:,[rule[0] in hard for rule in rules]].any(axis=1)
        return np.fromiter((combine_scores(model_score, rule_score, hard_hit, threshold)
                            for model_score, rule_score, hard_hit in zip(ml, peak, hard_matches)), dtype=float)
    gated = matched.copy()
    gated[:,[r[0]=="International_High_Limit" for r in rules]] &= (ml >= .15)[:,None]
    result = {}
    hybrid_decisions = {}
    for name, scores in [("Rules",strength),("XGBoost",ml),("Naive maximum",np.maximum(strength,ml)),
                         ("Hybrid",hybrid(matched)),("International requires ML >= 0.15",hybrid(gated))]:
        alerts,queue = decisions(scores,threshold,budget)
        result[name] = dict(threshold=counts(y,alerts),fixed_budget=counts(y,queue))
        if name in ("Hybrid", "International requires ML >= 0.15"):
            hybrid_decisions[name] = (alerts, queue)
    changes = {}
    for mode, original, alternative in zip(("threshold", "fixed_budget"), *hybrid_decisions.values()):
        changes[mode] = dict(fraud_gained=int(y[alternative & ~original].sum()),
                             fraud_lost=int(y[original & ~alternative].sum()),
                             false_alerts_removed=int((1-y[original & ~alternative]).sum()),
                             false_alerts_added=int((1-y[alternative & ~original]).sum()))
    artifact = OUTPUT / "corrected_holdout_model.ubj"
    model.save_model(artifact)
    return dict(unmatched_features=unmatched_features, unmatched_raw=sum(map(len,raw.values())), model_sha256=hashlib.sha256(artifact.read_bytes()).hexdigest(),
                test_ids_sha256=hashlib.sha256("\n".join(np.asarray(ids)[order]).encode()).hexdigest(),
                international_policy_changes=changes,train_rows=len(ytrain),train_frauds=int(ytrain.sum()),test_rows=len(y),test_frauds=int(y.sum()),
                cutoff=start,end=end,threshold=threshold,review_budget=budget,feature_columns=columns,
                rule_matches={r[0]:int(matched[:,i].sum()) for i,r in enumerate(rules)}, policies=result)


def main():
    ref = json.loads((OUTPUT/"results.json").read_text())
    frozen = OUTPUT/"rules.json"
    if hashlib.sha256(frozen.read_bytes()).hexdigest() != ref["hashes"]["rules.json"]:
        raise ValueError("Frozen rules have changed")
    columns = json.loads((ROOT/"ml_features/model_metadata.json").read_text())["feature_cols"]
    url = os.environ.get("DATABASE_URL",DEFAULT_DB).replace("postgresql+psycopg2:","postgresql:")
    with psycopg2.connect(url,connect_timeout=10) as db:
        db.set_session(readonly=True,isolation_level="REPEATABLE READ")
        result = evaluate(db,ref,columns,json.loads(frozen.read_text()))
    (OUTPUT/"corrected_results.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result["policies"],indent=2))


if __name__ == "__main__":
    main()
