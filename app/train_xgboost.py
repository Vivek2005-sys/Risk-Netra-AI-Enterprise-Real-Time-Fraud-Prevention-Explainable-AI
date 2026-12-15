import pandas as pd
import numpy as np
import xgboost as xgb
import joblib
import json
import os
import shutil
import sys
from datetime import datetime

# Add app to path
sys.path.append(os.path.join(os.path.dirname(__file__), '../'))
from app.database import engine
from sqlalchemy import text

def read_labeled_features(conn, feature_cols):
    quote = conn.dialect.identifier_preparer.quote_identifier
    # Use the exact scoring-time value for reviewed payments. Older snapshots and
    # features introduced after a decision can only be reconstructed by the batch job.
    params = {f"feature_{i}": name for i, name in enumerate(feature_cols)}
    projected = ", ".join(
        f"COALESCE(CAST(s.observations->'model_inputs'->>:{key} AS double precision), "
        f"f.{quote(name)}) AS {quote(name)}"
        for key, name in params.items()
    )
    query = text(f"""
        WITH latest AS (
            SELECT DISTINCT ON (transaction_score_id) transaction_score_id, outcome
            FROM transaction_reviews ORDER BY transaction_score_id, id DESC
        ), labeled AS (
            SELECT {projected}, f.transaction_date, (f.transaction_score_id IS NOT NULL) AS reviewed_live,
                   CASE WHEN f.transaction_score_id IS NULL THEN f.is_fraud
                        WHEN s.status = 'CLOSED' AND r.outcome = 'CONFIRMED_FRAUD' THEN 1
                        WHEN s.status = 'CLOSED' AND r.outcome = 'CONFIRMED_LEGITIMATE' THEN 0
                   END AS training_label
            FROM features f
            LEFT JOIN transaction_scores s ON s.id = f.transaction_score_id
            LEFT JOIN latest r ON r.transaction_score_id = f.transaction_score_id
        )
        SELECT {", ".join(quote(name) for name in feature_cols)}, reviewed_live, training_label AS is_fraud
        FROM labeled WHERE training_label IN (0, 1) ORDER BY transaction_date
    """)
    chunks = pd.read_sql(query, conn.execution_options(stream_results=True), params=params, chunksize=20000)
    return pd.concat((chunk.astype("float32") for chunk in chunks), ignore_index=True)

def train_champion_model():
    print(" Starting XGBoost Continuous Training Pipeline...")
    
    base_cols = [
        'amount', 'is_active_vpn', 'is_international',
        'minutes_since_last_txn_clean', 'gap_volatility_5tx_clean', 'amount_z_score', 'merchant_diversity_7d',
        'hour_of_day', 'is_night_txn', 'is_high_risk_category',
        'last7days_txn_count', 'last7days_amount_avg', 'last7days_amount_sum', 'last7days_amount_std',
        'last30days_txn_count', 'last30days_amount_avg', 'last30days_amount_sum', 'last30days_amount_std',
        'last90days_txn_count', 'last90days_amount_avg'
    ]
    
    with engine.connect() as conn:
        dynamic_cols = list(conn.execute(text("SELECT name FROM artifacts ORDER BY name")).scalars())
        feature_cols = base_cols + dynamic_cols
        df = read_labeled_features(conn, feature_cols)
    if len(df) < 50:
        raise ValueError("Retraining requires at least 50 precomputed feature rows.")
    reviewed_live_records = int(df.pop("reviewed_live").sum())
    labels = df.pop("is_fraud").astype(int)
    split_idx = int(len(df) * 0.8)
    X_train, X_test = df.iloc[:split_idx], df.iloc[split_idx:]
    y_train, y_test = labels.iloc[:split_idx], labels.iloc[split_idx:]

    # Handle Extreme Class Imbalance
    neg_count = (y_train == 0).sum()
    pos_count = (y_train == 1).sum()
    spw = neg_count / pos_count if pos_count > 0 else 1.0
    
    model = xgb.XGBClassifier(
        n_estimators=100,
        max_depth=4,
        learning_rate=0.1,
        use_label_encoder=False,
        eval_metric='logloss',
        scale_pos_weight=spw,
        n_jobs=2,
        random_state=42
    )
    
    # Fit with evaluation set
    model.fit(X_train, y_train, eval_set=[(X_train, y_train), (X_test, y_test)], verbose=False)
    
    # Validate on Unseen Test Data
    from sklearn.metrics import roc_auc_score, average_precision_score, precision_score, recall_score, confusion_matrix
    y_pred_proba = model.predict_proba(X_test)[:, 1]
    y_pred_bin = (y_pred_proba >= 0.30).astype(int)
    
    roc_auc = roc_auc_score(y_test, y_pred_proba)
    pr_auc = average_precision_score(y_test, y_pred_proba)
    prec = precision_score(y_test, y_pred_bin, zero_division=0)
    rec = recall_score(y_test, y_pred_bin, zero_division=0)
    tn, fp, fn, tp = confusion_matrix(y_test, y_pred_bin).ravel()
    fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
    print(f"Validation on Unseen Data (Test Set) -> ROC-AUC: {roc_auc:.4f} | PR-AUC: {pr_auc:.4f} | Precision: {prec:.4f} | Recall: {rec:.4f} | FPR: {fpr:.4f}")
    
    # Preserve the temporal validation metrics, then include recent confirmed
    # reviews in the model published for serving.
    positives = int(labels.sum())
    model.set_params(scale_pos_weight=(len(labels) - positives) / max(positives, 1))
    model.fit(df, labels, verbose=False)

    # 5b. Log Experiment & Register Model in MLflow
    registered_version = None
    mlflow_run_id = None
    try:
        import mlflow
        import mlflow.xgboost
        mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", "http://mlflow:5000"))
        mlflow.set_experiment("RiskNetra_Production")
        with mlflow.start_run(run_name=f"champion_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}") as run:
            mlflow.log_params({
                "model_type": "XGBClassifier",
                "decision_threshold": 0.30,
                "total_records": len(df),
                "reviewed_live_records": reviewed_live_records,
                "fraud_records": int(labels.sum()),
                "num_features": len(feature_cols),
                "dynamic_artifacts": len(dynamic_cols)
            })
            mlflow.log_metrics({
                "roc_auc": float(roc_auc),
                "pr_auc": float(pr_auc),
                "precision": float(prec),
                "recall": float(rec),
                "fpr": float(fpr),
                "false_positives": int(fp)
            })
            mlflow.xgboost.log_model(
                model,
                artifact_path="model",
                registered_model_name="RiskNetra_Champion"
            )
            mlflow_run_id = run.info.run_id
            versions = mlflow.MlflowClient().search_model_versions("name='RiskNetra_Champion'")
            registered_version = next(v.version for v in versions if v.run_id == mlflow_run_id)
            print(f"✅ Logged & registered model in MLflow (Run ID: {mlflow_run_id})")
    except Exception as e:
        print(f"⚠️ MLflow logging skipped (server unreachable): {e}")

    # 6. Save Model and Metadata
    print("Saving Model & Metadata...")
    
    os.makedirs("./ml_features", exist_ok=True)
    joblib.dump(model, "./ml_features/champion_model.tmp")
    from app.model_snapshot import digest
    checksum = digest("./ml_features/champion_model.tmp")
    
    metadata = {
        "trained_at": datetime.utcnow().isoformat(),
        "total_records": len(df),
        "reviewed_live_records": reviewed_live_records,
        "fraud_records": int(labels.sum()),
        "feature_cols": feature_cols,
        "dynamic_artifacts_included": len(dynamic_cols),
        "roc_auc": round(float(roc_auc), 4),
        "pr_auc": round(float(pr_auc), 4),
        "mlflow_run_id": mlflow_run_id,
        "model_version": registered_version,
        "model_sha256": checksum
    }
    
    with open("./ml_features/model_metadata.tmp", "w") as f:
        json.dump(metadata, f, indent=4)
        
    # Publish an immutable model before switching the metadata pointer. Readers
    # that already loaded the previous metadata can finish with its model.
    archive = os.path.join("./ml_features", "versions")
    os.makedirs(archive, exist_ok=True)
    version_path = os.path.join(archive, checksum + ".pkl")
    shutil.copyfile("./ml_features/champion_model.tmp", version_path + ".tmp")
    os.replace(version_path + ".tmp", version_path)
    os.replace("./ml_features/model_metadata.tmp", "./ml_features/model_metadata.json")
    os.replace("./ml_features/champion_model.tmp", "./ml_features/champion_model.pkl")
    print(f"XGBoost Training Complete! Model deployed with {len(feature_cols)} features.")
    return metadata

if __name__ == "__main__":
    train_champion_model()
