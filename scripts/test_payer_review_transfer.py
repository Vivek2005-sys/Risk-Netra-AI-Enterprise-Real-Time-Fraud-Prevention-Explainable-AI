"""Run from the project root with the training worker environment. Fits models in memory."""
from datetime import datetime, timedelta
from pathlib import Path
import sys
import gc
import tempfile

import numpy as np

import joblib
import pandas as pd
from sklearn.base import clone
from sqlalchemy import text
from sqlalchemy.orm import Session

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from app.compute_features import compute_batch
from app.database import engine
from app.train_xgboost import read_labeled_features
from ml_features.observations import get_observation_snapshot


def sample_features(conn, cols):
    # Session-local tables shadow the real ones, even for the project's own SQL.
    for table in ('transactions', 'transaction_scores', 'transaction_reviews', 'features'):
        conn.execute(text(f'CREATE TEMP TABLE {table} AS SELECT * FROM public.{table} WITH NO DATA'))
    now = datetime(2026, 12, 10, 12)
    history = []
    for payer in (100, 101):
        for i, amount in enumerate([500, 750, 1000, 600, 900, 650, 800, 800]):
            history.append(dict(customer_id=payer, amount=amount, merchant='Market',
                                merchant_category='Groceries', is_active_vpn=False,
                                is_international=False, transaction_date=now-timedelta(days=16-2*i)))
    keys = list(history[0])
    conn.execute(text(f"INSERT INTO pg_temp.transactions ({','.join(keys)}) VALUES "
                      f"({','.join(':'+k for k in keys)})"), history)
    def snapshot(db, payer, when, international=False):
        data = get_observation_snapshot(db, payer, 4790, 'Groceries', when)
        data.update(amount=4790, is_active_vpn=0, is_international=int(international))
        return pd.DataFrame([data])[cols].astype('float32')

    with Session(bind=conn) as db:
        probes = pd.concat([snapshot(db, 100, now), snapshot(db, 101, now),
                            snapshot(db, 101, now.replace(hour=2), True)], ignore_index=True)
    assert probes.iloc[0].equals(probes.iloc[1])
    current = dict(history[0], amount=4790, transaction_date=now)
    artifacts = pd.read_sql(text('SELECT * FROM artifacts ORDER BY name'), conn)
    frame, _ = compute_batch(pd.DataFrame(history[:8]+[current]), artifacts, ['Groceries'])
    reviewed = frame.tail(1)[cols].copy()
    reviewed['transaction_score_id'] = 'feedback-test-100'
    reviewed['transaction_date'] = now
    reviewed.to_sql('features', conn, schema=conn.scalar(text('SELECT pg_my_temp_schema()::regnamespace::text')),
                    if_exists='append', index=False)
    conn.execute(text("INSERT INTO pg_temp.transaction_scores (id,status) VALUES ('feedback-test-100','CLOSED')"))
    conn.execute(text("INSERT INTO pg_temp.transaction_reviews (id,transaction_score_id,outcome) "
                      "VALUES (1,'feedback-test-100','CONFIRMED_LEGITIMATE')"))
    extra = read_labeled_features(conn, cols)
    assert len(extra) == 1 and extra.iloc[0]['is_fraud'] == 0 and extra.iloc[0]['reviewed_live'] == 1
    return probes, extra


def fit_and_score(template, features, y, probes):
    positives = y.sum()
    model = clone(template).set_params(scale_pos_weight=(len(y)-positives)/positives)
    model.fit(features, y, verbose=False)
    return model.predict_proba(probes)[:, 1]


def main():
    template = joblib.load(ROOT / 'ml_features/champion_model.pkl')
    cols = list(template.get_booster().feature_names)
    with engine.connect() as conn:
        probes, extra = sample_features(conn, cols)
        conn.rollback()
    with engine.connect() as conn:
        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY'))
        print('Reading labeled training rows...', flush=True)
        rows = read_labeled_features(conn, cols)
    print(f'Baseline rows: {len(rows):,}. With one confirmed review: {len(rows)+1:,}.', flush=True)
    saved = template.predict_proba(probes)[:, 1]
    with tempfile.TemporaryDirectory() as scratch:
        matrix = np.memmap(Path(scratch) / 'features.bin', dtype='float32', mode='w+',
                           shape=(len(rows)+1, len(cols)))
        for start in range(0, len(rows), 20000):
            batch = rows.iloc[start:start+20000]
            matrix[start:start+len(batch)] = batch[cols].to_numpy()
        matrix[-1] = extra[cols].iloc[0].to_numpy()
        matrix.flush()
        labels = np.append(rows['is_fraud'].to_numpy(), np.float32(0))
        del rows, batch
        gc.collect()
        data = pd.DataFrame(matrix, columns=cols, copy=False)
        before = fit_and_score(template, data.iloc[:-1], labels[:-1], probes)
        print('Baseline scores:', before, flush=True)
        after = fit_and_score(template, data, labels, probes)
        del data, matrix
    for i, name in enumerate(['100 domestic noon', '101 domestic noon', '101 international 2am']):
        print(f'{name}: saved={saved[i]:.8f} before={before[i]:.8f} after={after[i]:.8f} '
              f'ML alert (0.30): {before[i] >= .30} -> {after[i] >= .30}')
    assert before[0] == before[1] and after[0] == after[1]


if __name__ == '__main__':
    main()
