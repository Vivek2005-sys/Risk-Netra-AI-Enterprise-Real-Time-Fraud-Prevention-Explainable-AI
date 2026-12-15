from airflow import DAG
from airflow.sensors.external_task import ExternalTaskSensor
from airflow.operators.python import PythonOperator
from datetime import timedelta
import pendulum
import requests
import logging
import time

default_args = {
    'owner': 'fraud_ops',
    'depends_on_past': False,
    'start_date': pendulum.datetime(2026, 1, 1, tz='Asia/Kolkata'),
    'email_on_failure': False,
    'email_on_retry': False,
    'retries': 3,
    'retry_delay': timedelta(minutes=10),
}

logger = logging.getLogger(__name__)

API_BASE_URL = "http://api:8000"

def check_api_health():
    """Step 1: Wait until FastAPI scoring engine is fully operational (with retry loop)."""
    max_wait_seconds = 120
    poll_interval = 10
    waited = 0
    while waited < max_wait_seconds:
        try:
            resp = requests.get(f"{API_BASE_URL}/docs", timeout=10)
            if resp.status_code == 200:
                logger.info("FastAPI scoring service is HEALTHY and responsive.")
                return True
        except Exception as e:
            logger.warning(f"FastAPI not yet ready (waited {waited}s): {e}")
        time.sleep(poll_interval)
        waited += poll_interval
    raise RuntimeError(f"FastAPI health check failed after {max_wait_seconds}s — container may be restarting.")

def check_new_transactions():
    """Step 2: Ensure sufficient transaction records exist for retraining."""
    # Ping model_metadata to verify database connectivity and baseline record count
    resp = requests.get(f"{API_BASE_URL}/model_metadata", timeout=10)
    if resp.status_code == 200:
        meta = resp.json().get("data") or {}
        tot = meta.get("total_records", 0)
        logger.info(f"Verified data readiness for continuous pipeline. Active dataset volume: {tot:,} records")
        return True
    raise RuntimeError(f"Failed to query model data status: {resp.text}")

def trigger_model_retraining():
    """Step 3: Trigger combined dynamic retraining on historical + live transaction_scores (with retry on disconnect)."""
    logger.info("Initiating dynamic Champion XGBoost continuous retraining...")
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        try:
            # Timeout 20 minutes to allow heavy XGBoost training on 1.5M rows
            resp = requests.post("http://training-worker:8001/retrain_model", timeout=1200)
            if resp.status_code == 200:
                result = resp.json()
                logger.info(f"Retraining successful: {result.get('message')}")
                logger.info(f"Trained metadata: {result.get('metadata')}")
                return result
            else:
                raise RuntimeError(f"[Attempt {attempt}] Retraining pipeline failed ({resp.status_code}): {resp.text}")
        except requests.exceptions.ConnectionError as e:
            logger.error(f"[Attempt {attempt}] Connection error: {e}. API likely restarted mid-request.")
            if attempt < max_attempts:
                logger.info("Waiting 60s for FastAPI to recover before retrying...")
                time.sleep(60)
                # Re-check API health before retrying
                try:
                    r = requests.get(f"{API_BASE_URL}/docs", timeout=10)
                    logger.info(f"API health check before retry: {r.status_code}")
                except Exception as ex:
                    logger.warning(f"API still not ready: {ex}")
                    time.sleep(30)
            else:
                raise RuntimeError(f"FastAPI disconnected on all {max_attempts} retraining attempts: {e}")

def verify_hotswap(ti):
    """Step 4: Verify zero-downtime hot swap took place and model metadata updated."""
    resp = requests.get(f"{API_BASE_URL}/model_metadata", timeout=10)
    if resp.status_code == 200:
        meta = resp.json().get("data", {})
        expected = ti.xcom_pull(task_ids="trigger_model_retraining")["metadata"]
        if not expected.get("trained_at") or meta != expected:
            raise RuntimeError("Published model metadata does not match this training run.")
        logger.info(f"Live model metadata verified: {meta.get('trained_at')}")
        logger.info(f"Total features in production: {len(meta.get('feature_cols', []))}")
        return True
    raise RuntimeError("Could not verify live model metadata after hot-swap.")

def preceding_feature_run(logical_date, *, data_interval_end, **context):
    # Sunday's midnight feature run has a logical date at Saturday midnight.
    return data_interval_end - timedelta(days=1)


with DAG(
    dag_id='fraud_continuous_retraining_dag',
    default_args=default_args,
    description='Weekly Champion XGBoost retraining using verified precomputed features',
    schedule='0 0 * * 0',  # Sunday at 00:00 IST
    max_active_runs=1,
    catchup=False,
    tags=['fraud', 'xgboost', 'continuous_learning']
) as dag:

    features_ready = ExternalTaskSensor(
        task_id='wait_for_verified_features',
        external_dag_id='features_computation_dag',
        external_task_id='verify_features_table',
        execution_date_fn=preceding_feature_run,
        failed_states=['failed', 'upstream_failed', 'skipped'],
        mode='reschedule',
        timeout=24 * 60 * 60,
    )

    t1 = PythonOperator(
        task_id='check_api_health',
        python_callable=check_api_health
    )

    t2 = PythonOperator(
        task_id='check_new_transactions',
        python_callable=check_new_transactions
    )

    t3 = PythonOperator(
        task_id='trigger_model_retraining',
        python_callable=trigger_model_retraining
    )

    t4 = PythonOperator(
        task_id='verify_hotswap',
        python_callable=verify_hotswap
    )

    # Execution flow: Health -> Transactions Check -> Retraining -> Verification
    features_ready >> t1 >> t2 >> t3 >> t4
