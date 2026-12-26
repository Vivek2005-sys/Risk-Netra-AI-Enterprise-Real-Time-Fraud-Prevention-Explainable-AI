import pandas as pd
from itertools import groupby
from operator import attrgetter
import os
import sys
from datetime import datetime
from io import StringIO
from sqlalchemy import text

# Add app to path
sys.path.append(os.path.join(os.path.dirname(__file__), '../'))
from app.database import engine
from ml_features.point_in_time import transaction_features

def compute_and_save_features():
    """
    Features / Profiles Pipeline:
    1. Fetches historical + live scored transactions.
    2. Discovers dynamic artifacts from the database.
    3. Computes time gaps, rolling window profiles (7d, 30d, 90d, 24h) and custom artifacts.
    4. Persists the fully-computed feature matrix to the 'features' table in PostgreSQL.
    """
    print("🚀 Starting Feature / Profile Computation Pipeline...")
    
    # 1. Fetch Transactions
    print("📥 Fetching historical + live scored transactions...")
    query = """
        WITH combined AS (
            -- 1. Baseline Historical Transactions
            SELECT 
                customer_id, 
                amount, 
                merchant, 
                merchant_category, 
                transaction_date, 
                is_active_vpn, 
                is_international, 
                is_fraud, NULL::text AS transaction_score_id
            FROM transactions
            
            UNION ALL
            
            -- 2. Live Scored Transactions from FastAPI /score endpoint
            SELECT 
                customer_id, 
                amount, 
                merchant, 
                merchant_category, 
                transaction_date, 
                is_active_vpn, 
                is_international,
                NULL::integer AS is_fraud, id AS transaction_score_id
            FROM transaction_scores
        )
        SELECT * FROM combined ORDER BY customer_id, transaction_date;
    """
    # 2. Fetch Custom Dynamic Artifacts
    print("🔍 Fetching Dynamic Artifact Definitions...")
    total = 0
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(492871)"))
        artifacts = pd.read_sql("SELECT name, lookback_hours, aggregation FROM artifacts ORDER BY name", conn)
        categories = pd.read_sql("SELECT merchant_category FROM transactions UNION SELECT merchant_category FROM transaction_scores", conn)
        categories = sorted(categories['merchant_category'].dropna())
        pending = None
        with conn.execute(text(query).execution_options(stream_results=True)) as rows:
            columns = list(rows.keys())
            while True:
                batch = rows.fetchmany(30000)
                if not batch and pending is None:
                    break
                frame = pd.DataFrame.from_records(batch, columns=columns)
                for column in ('customer_id', 'is_fraud'):
                    frame[column] = frame[column].astype('Int64')
                if pending is not None:
                    frame = pd.concat([pending, frame], ignore_index=True) if batch else pending
                if batch:
                    # Keep the last customer's complete history together across fetches.
                    last = frame.customer_id.iloc[-1]
                    tail = frame.customer_id.isna() if pd.isna(last) else frame.customer_id.eq(last)
                    pending = frame.loc[tail].copy()
                    frame = frame.loc[~tail]
                else:
                    pending = None
                if frame.empty:
                    continue
                frame, dynamic_cols = compute_batch(frame, artifacts, categories)
                if total == 0:
                    frame.head(0).to_sql('features_build', conn, if_exists='replace', index=False)
                data = StringIO()
                frame.to_csv(data, index=False, header=False)
                data.seek(0)
                with conn.connection.cursor() as cursor:
                    cursor.copy_expert("COPY features_build FROM STDIN WITH (FORMAT CSV)", data)
                total += len(frame)
                print(f"Computed features for {total:,} transactions", flush=True)
        if total < 50:
            raise ValueError(f"Insufficient transaction volume ({total}). Minimum 50 required.")
        conn.execute(text("DROP TABLE IF EXISTS features"))
        conn.execute(text("ALTER TABLE features_build RENAME TO features"))
    return {"computed_at": datetime.utcnow().isoformat(), "total_records": total,
            "total_features": len(frame.columns), "dynamic_artifacts": dynamic_cols}


def compute_batch(df, artifacts, categories):
    df = df.sort_values(["customer_id", "transaction_date"]).reset_index(drop=True)
    definitions = list(artifacts.itertuples(index=False))
    columns = ["customer_id", "transaction_date", "amount", "merchant", "merchant_category",
               "is_active_vpn", "is_international"]
    records = df[columns].itertuples(index=False)
    features = []
    for _, group in groupby(records, key=attrgetter("customer_id")):
        history = list(group)
        dates = [pd.Timestamp(r.transaction_date).to_pydatetime() for r in history]
        for row, moment in zip(history, dates):
            features.append(transaction_features(history, dates, moment, row.amount,
                                                 row.merchant_category, definitions))
    df = df.join(pd.DataFrame.from_records(features))
    df["merchant_code"] = pd.Categorical(df["merchant_category"], categories=categories).codes
    df["is_active_vpn"] = df["is_active_vpn"].astype(int)
    df["is_international"] = df["is_international"].astype(int)
    return df, [a.name for a in definitions]


if __name__ == "__main__":
    compute_and_save_features()
