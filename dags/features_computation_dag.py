from airflow import DAG
from airflow.datasets import Dataset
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
                logger.info("FastAPI service is HEALTHY and responsive.")
                return True
        except Exception as e:
            logger.warning(f"FastAPI not yet ready (waited {waited}s): {e}")
        time.sleep(poll_interval)
        waited += poll_interval
    raise RuntimeError(f"FastAPI health check failed after {max_wait_seconds}s — container may be restarting.")

def compute_profiles_and_features():
    """Step 2: Trigger the dedicated feature and profile computation pipeline (with retry on disconnect)."""
    logger.info("Triggering feature and profile calculation pipeline...")
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        try:
            # Timeout 20 minutes to allow O(n) rolling window computations on 1.5M rows
            resp = requests.post("http://training-worker:8001/compute_features", timeout=1200)
            if resp.status_code == 200:
                result = resp.json()
                logger.info(f"Features computation completed: {result.get('message')}")
                logger.info(f"Feature summary: {result.get('summary')}")
                return result
            elif resp.status_code == 404:
                raise RuntimeError(
                    f"[Attempt {attempt}] /compute_features returned 404 — "
                    f"FastAPI may have restarted and not fully loaded. Retrying after 30s..."
                )
            else:
                raise RuntimeError(f"[Attempt {attempt}] Features computation failed ({resp.status_code}): {resp.text}")
        except (requests.exceptions.ConnectionError,) as e:
            logger.error(f"[Attempt {attempt}] Connection error: {e}. API likely restarted mid-request.")
            if attempt < max_attempts:
                logger.info("Waiting 60s for FastAPI to recover before retrying...")
                time.sleep(60)
            else:
                raise RuntimeError(f"FastAPI disconnected on all {max_attempts} attempts: {e}")

def verify_features_table(ti):
    """Publish the dataset only after the API confirms a committed feature build."""
    result = ti.xcom_pull(task_ids="compute_profiles_and_features") or {}
    summary = result.get("summary") or {}
    if result.get("status") != "success" or summary.get("total_records", 0) < 50:
        raise RuntimeError(f"Missing or insufficient committed feature build: {summary}")
    logger.info("Verified committed feature build: %s", summary)
    return True

# Features DAG Definition: Daily at 00:00 IST
with DAG(
    dag_id='features_computation_dag',
    default_args=default_args,
    description='Pipeline to compute rolling profiles, time deltas, and dynamic artifacts into the features table',
    schedule='0 0 * * *',  # Daily at 00:00 IST
    catchup=False,
    max_active_runs=1,
    tags=['fraud', 'features', 'profiles', 'feature_store']
) as dag:

    t1 = PythonOperator(
        task_id='check_api_health',
        python_callable=check_api_health
    )

    t2 = PythonOperator(
        task_id='compute_profiles_and_features',
        python_callable=compute_profiles_and_features
    )

    t3 = PythonOperator(
        task_id='verify_features_table',
        outlets=[Dataset("postgres://fraud_db/public/features")],
        python_callable=verify_features_table
    )

    t1 >> t2 >> t3
