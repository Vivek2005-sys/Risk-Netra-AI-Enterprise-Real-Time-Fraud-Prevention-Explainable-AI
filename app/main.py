from fastapi import Request
from fastapi.responses import RedirectResponse
import json
import os
import asyncio
import time
from uuid import UUID, uuid4
from app.utils.imap_listener import start_email_poller
import joblib
import pandas as pd
from datetime import datetime, date, timedelta
from typing import Optional, List, Dict, Any
from contextlib import asynccontextmanager
import logging
import traceback
import pandas as pd
from datetime import datetime, timedelta
from fastapi import Depends
from sqlalchemy.orm import Session
from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session
from pydantic import BaseModel
from json_logic import jsonLogic
import shap
from . import models, database
from rules import rule_engine
from rules.hard_rules import HARD_RULE_NAMES, combine_scores

# Automatically creates tables in PostgreSQL if they do not exist
models.Base.metadata.create_all(bind=database.engine)

# --- ML CHAMPION MODEL & FEATURE CONFIGURATION ---
# Default fallback features
DEFAULT_FEATURE_COLS = [
    'amount', 'is_active_vpn', 'is_international',
    'minutes_since_last_txn_clean', 'gap_volatility_5tx_clean', 'amount_z_score', 'merchant_diversity_7d',
    'hour_of_day', 'is_night_txn', 'is_high_risk_category',
    'p7d_txn_count', 'p7d_avg_amount', 'p7d_sum_amount', 'p7d_std_amount',
    'p30d_txn_count', 'p30d_avg_amount', 'p30d_sum_amount', 'p30d_std_amount',
    'p90d_txn_count', 'p90d_avg_amount'
]

DECISION_THRESHOLD = 0.30
ml_artifacts: Dict[str, Any] = {}


def load_ml_artifacts():
    global ml_artifacts
    from app.model_snapshot import load_snapshot
    model, metadata, identity = load_snapshot("ml_features")
    snapshot = {"champion_model": model, "metadata": metadata, "identity": identity,
                "feature_cols": metadata["feature_cols"], "explainer": shap.TreeExplainer(model)}
    ml_artifacts = snapshot

# --- FASTAPI LIFESPAN (Load Model Once on Startup) ---
@asynccontextmanager
async def lifespan(app: FastAPI):
    load_ml_artifacts()
    
    # Start the background email poller
    asyncio.create_task(start_email_poller())
    print("Application Startup Complete - Models Loaded and Email Poller Started")

    yield
    ml_artifacts.clear()

app = FastAPI(title="Fraud Detection API", lifespan=lifespan)

@app.middleware("http")
async def log_request(request: Request, call_next):
    try:
        request_id = UUID(request.headers.get("X-Request-ID", "")).hex
    except ValueError:
        request_id = uuid4().hex
    started = time.monotonic()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        route = request.scope.get("route")
        logging.getLogger("uvicorn.error").info(
            "request_id=%s method=%s route=%s status=%s duration_ms=%.1f",
            request_id, request.method, getattr(route, "path", "unmatched"),
            status, (time.monotonic() - started) * 1000,
        )


@app.get("/model_metadata")
def get_model_metadata():
    """Returns the currently loaded ML model metadata for the UI."""
    return {"status": "success", "data": ml_artifacts["metadata"]}

@app.post("/reload_model")
def reload_model():
    """Hot-swaps the XGBoost model in RAM dynamically."""
    load_ml_artifacts()
    return {"status": "success", "message": "Model and features reloaded dynamically."}

@app.post("/compute_features")
@app.post("/retrain_model")
def forward_training_job(request: Request):
    return RedirectResponse("http://training-worker:8001" + request.url.path, status_code=307)

# --- LOAD RULES DYNAMICALLY ---
print("Loading JSON Logic Rules from rules.json...")
try:
    with open('./rules/rules.json', 'r') as f:
        rules_data = json.load(f)
    LEGACY_RULES = rules_data.get('rules', [])
    print(f"Successfully loaded {len(LEGACY_RULES)} rules.")
except Exception as e:
    print(f"Warning: Could not load rules.json: {e}")
    LEGACY_RULES = []

# Dependency to safely open and close the database session
def get_db():
    db = database.SessionLocal()
    try:
        yield db
    finally:
        db.close()


# --- Pydantic Schemas (Input Data Shapes) ---

class CustomerRequest(BaseModel):
    first_name: str
    last_name: str
    email: str
    phone_number: str
    date_of_birth: date
    city: str
    state: str

class TransactionRequest(BaseModel):
    customer_id: int
    amount: float
    txn_type: str
    merchant : str
    merchant_category: str
    is_active_vpn: Optional[bool] = False
    is_international: Optional[bool] = False
    transaction_date: Optional[datetime] = None

class RuleTrigger(BaseModel):
    rule_id: str
    rule_name: str
    score_impact: float
    description: str

class ScoreResponse(BaseModel):
    customer_id: int
    amount: float
    final_score: float
    results: Dict[str, Any]

# --- Endpoints ---

@app.get("/")
def read_root():
    return {"status": "System Online"}


# --- CUSTOMER ENDPOINTS ---

@app.post("/customers")
def create_customer(cust: CustomerRequest, db: Session = Depends(get_db)):
    db_cust = models.Customer(
        first_name=cust.first_name,
        last_name=cust.last_name,
        email=cust.email,
        phone_number=cust.phone_number,
        date_of_birth=cust.date_of_birth,
        city=cust.city,
        state=cust.state
    )
    db.add(db_cust)
    db.commit()
    db.refresh(db_cust)
    return {
        "status": "success",
        "customer_id": db_cust.id,
        "first_name": db_cust.first_name,
        "last_name": db_cust.last_name,
        "city": db_cust.city,
        "state": db_cust.state
    }


@app.get("/customers")
def get_all_customers(db: Session = Depends(get_db)):
    customers = db.query(models.Customer).all()
    return {
        "status": "success",
        "total_results": len(customers),
        "data": customers
    }


@app.delete("/customers/{customer_id}")
def delete_customer(customer_id: int, db: Session = Depends(get_db)):
    cust = db.query(models.Customer).filter(models.Customer.id == customer_id).first()

    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found")

    db.delete(cust)
    db.commit()

    return {
        "status": "success",
        "message": f"Customer {customer_id} permanently deleted."
    }


# --- TRANSACTION ENDPOINTS ---

@app.post("/transactions")
def create_transaction(txn: TransactionRequest, db: Session = Depends(get_db)):
    txn_time = txn.transaction_date or datetime.utcnow()

    db_txn = models.Transaction(
        customer_id=txn.customer_id,
        amount=txn.amount,
        merchant=txn.merchant,
        txn_type=txn.txn_type,
        merchant_category=txn.merchant_category,
        is_active_vpn=txn.is_active_vpn,
        is_international=txn.is_international,
        transaction_date=txn_time,
        is_fraud=0
    )
    db.add(db_txn)
    db.commit()
    db.refresh(db_txn)

    return {
        "status": "success",
        "transaction_id": db_txn.id,
        "customer_id": db_txn.customer_id,
        "amount": db_txn.amount,
        "merchant": db_txn.merchant
    }


@app.get("/transactions")
def get_all_transactions(db: Session = Depends(get_db)):
    transactions = db.query(models.Transaction).all()
    return {
        "status": "success",
        "total_results": len(transactions),
        "data": transactions
    }


@app.get("/transactions/{transaction_id}")
def get_transaction(transaction_id: str, db: Session = Depends(get_db)):
    txn = db.query(models.Transaction).filter(models.Transaction.id == transaction_id).first()

    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")

    return {"status": "success", "data": txn}




logger = logging.getLogger("uvicorn.error")

@app.post("/score", response_model=ScoreResponse)
def score_transaction(txn: TransactionRequest, db: Session = Depends(get_db)):
    txn_time = txn.transaction_date or (datetime.utcnow() + timedelta(hours=5, minutes=30))
    txn_time = txn_time.replace(tzinfo=None)

    # 1. Evaluate Rule Engine & Retrieve Computed Feature Snapshot
    total_score, max_rule_score, risk_level, current_velocity, triggered_rules, observations = rule_engine.evaluate_transaction(db, txn, txn_time)

    # 2. Evaluate ML Champion Model using the returned 'observations' snapshot
    snapshot = ml_artifacts
    model_version = None
    ml_model = snapshot.get("champion_model")
    ml_score = 0.0
    ml_explanation = []
    ml_narrative = "Explainability skipped."

    if ml_model is not None and isinstance(observations, dict):
        try:
            # Flatten features from transaction and ml_snapshot
            flat_features = {
                'amount': txn.amount,
                'is_active_vpn': int(txn.is_active_vpn) if txn.is_active_vpn else 0,
                'is_international': int(txn.is_international) if txn.is_international else 0
            }
            
            ml_snapshot = observations.get("ml_features", {})
            flat_features.update(ml_snapshot)
            
            df_input = pd.DataFrame([flat_features])

            # [ADDITION 1] Convert booleans to integers (XGBoost requirement)
            for col in df_input.columns:
                if df_input[col].dtype == 'bool':
                    df_input[col] = df_input[col].astype(int)

            # [ADDITION 2] Ensure missing expected columns exist and log mismatches
            current_feature_cols = snapshot.get("feature_cols", [])
            missing_cols = [c for c in current_feature_cols if c not in df_input.columns]
            if missing_cols:
                logger.warning(f"⚠️ Features missing from observations (defaulted to 0.0): {missing_cols}")
                for col in missing_cols:
                    df_input[col] = 0.0

            # Select exact feature set in strict training column order
            X_input = df_input[current_feature_cols].astype(float)

            # [ADDITION 3] Predict probability
            probs = ml_model.predict_proba(X_input)
            observations["model_inputs"] = X_input.iloc[0].to_dict()
            ml_score = float(probs[0][1])
            model_version = snapshot["identity"]
            logger.info(f"✅ Calculated ML Fraud Score: {ml_score:.4f}")

            # [ADDITION 4] Compute SHAP Explainability
            explainer = snapshot.get("explainer")
            if explainer:
                try:
                    from ml_features.shap_explainer import generate_explanation
                    ml_explanation, ml_narrative = generate_explanation(explainer, X_input, current_feature_cols, ml_score, DECISION_THRESHOLD)
                except Exception as e:
                    logger.error(f"⚠️ SHAP Explanation Failed: {e}")
                    logger.error(traceback.format_exc())

        except Exception as e:
            logger.error(f"❌ ML Prediction Failed: {str(e)}")
            logger.error(traceback.format_exc())
            ml_score = 0.0
            ml_explanation = [{"error": "SHAP explanation failed"}]
            ml_narrative = "Explainability engine encountered an error."
    else:
        logger.warning(f"⚠️ Skipping ML Scoring: Model loaded={ml_model is not None}, Dict snapshot={isinstance(observations, dict)}")

    # 3. Compute Max Risk & Final Decision Action via Corroborated Hybrid Arbitration
    has_hard_rule = any(rule["rule_name"] in HARD_RULE_NAMES for rule in triggered_rules)
    unified_score = combine_scores(ml_score, max_rule_score, has_hard_rule, DECISION_THRESHOLD)

    if max_rule_score >= 100 or unified_score >= 0.70 or (has_hard_rule and unified_score >= 0.50):
        final_action = "BLOCK"
        final_risk_level = "HIGH"
    elif unified_score >= DECISION_THRESHOLD:
        final_action = "REVIEW"
        final_risk_level = "MEDIUM"
    else:
        final_action = "ALLOW"
        final_risk_level = "LOW"

    # 4. Save Test Data to Database
    results = {
        "model_version": model_version,
        "max_rule_score": max_rule_score,
        "ml_fraud_score": ml_score,
        "ml_explanation": ml_explanation,
        "ml_narrative": ml_narrative,
        "risk_level": final_risk_level,
        "final_action": final_action,
        "triggered_rules": triggered_rules
    }

    new_test_score = models.TransactionScore(
        customer_id=txn.customer_id,
        amount=txn.amount,
        merchant=txn.merchant,
        txn_type=txn.txn_type,
        merchant_category=txn.merchant_category,
        transaction_date=txn_time,
        is_active_vpn=txn.is_active_vpn,
        is_international=txn.is_international,
        observations=observations,
        results=results,
        velocity_30m_count=current_velocity,
        final_score=unified_score
    )
    db.add(new_test_score)
    db.commit()

    # Non-blocking background sync to Supabase so Streamlit Cloud updates in real time
    def _sync_to_supabase(row_data):
        try:
            import psycopg2, json, os
            supa_url = os.getenv(
                "SUPABASE_URL",
                "postgresql://postgres.gpsnxxeuffmwpyeipqml:%265bb5rB2bwVafpK@aws-1-ap-southeast-1.pooler.supabase.com:6543/postgres?sslmode=require"
            )
            conn = psycopg2.connect(supa_url, connect_timeout=5)
            cur = conn.cursor()
            cur.execute(
                """INSERT INTO transaction_scores
                   (id, customer_id, amount, merchant, merchant_category, transaction_date,
                    is_active_vpn, is_international, observations, results, velocity_30m_count,
                    final_score, status, txn_type)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO NOTHING;""",
                row_data
            )
            conn.commit()
            cur.close()
            conn.close()
        except Exception as ex:
            logger.warning(f"Supabase background sync skipped: {ex}")

    import threading, json
    threading.Thread(
        target=_sync_to_supabase,
        args=((
            str(new_test_score.id), new_test_score.customer_id, new_test_score.amount,
            new_test_score.merchant, new_test_score.merchant_category, new_test_score.transaction_date,
            new_test_score.is_active_vpn, new_test_score.is_international,
            json.dumps(new_test_score.observations), json.dumps(new_test_score.results),
            new_test_score.velocity_30m_count, new_test_score.final_score,
            new_test_score.status or "OPEN", new_test_score.txn_type or "Credit Card"
        ),),
        daemon=True
    ).start()

    # 5. Return Unified Hybrid Response
    return ScoreResponse(
        customer_id=txn.customer_id,
        amount=txn.amount,
        final_score=unified_score,
        results=results
    )
