"""
Kafka Scoring Consumer Service.
Continuously reads transactions from 'transactions.raw',
evaluates them through the Rule Engine + XGBoost Champion model,
and outputs the final risk decision.
"""
import sys
import os
import json
import traceback
from datetime import datetime
from dotenv import load_dotenv

# Ensure root project directory is on sys.path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Load database configuration
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", ".env"))

import pandas as pd
import joblib
from kafka import KafkaConsumer, KafkaProducer
from pydantic import BaseModel
from typing import Optional

from app.database import SessionLocal
from app.score_sync import queue_score
from app import models
from rules import rule_engine

BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:29092")
RAW_TOPIC = "transactions.raw"
SCORED_TOPIC = "transactions.scored"
ALERTS_TOPIC = "transactions.alerts"
CONSUMER_GROUP = "fraud_scoring_workers"
DECISION_THRESHOLD = 0.40

class TransactionPayload(BaseModel):
    customer_id: int
    amount: float
    txn_type: str = "Card"
    merchant: Optional[str] = "Unknown"
    merchant_category: str = "Retail"
    is_active_vpn: Optional[bool] = False
    is_international: Optional[bool] = False
    transaction_date: Optional[datetime] = None

class ScoringConsumer:
    def __init__(self, bootstrap_servers=BOOTSTRAP_SERVERS):
        print(f"[INIT] Connecting KafkaConsumer to {bootstrap_servers} on topic '{RAW_TOPIC}'...")
        self.consumer = KafkaConsumer(
            RAW_TOPIC,
            bootstrap_servers=bootstrap_servers,
            group_id=CONSUMER_GROUP,
            # Start from earliest so existing unread messages are processed
            auto_offset_reset="earliest",
            enable_auto_commit=True,
            key_deserializer=lambda k: k.decode("utf-8") if k else None,
            value_deserializer=lambda v: json.loads(v.decode("utf-8")),
            consumer_timeout_ms=10000  # Poll timeout for batch testing
        )

        # Producer to emit scored results downstream
        self.producer = KafkaProducer(
            bootstrap_servers=bootstrap_servers,
            key_serializer=lambda k: str(k).encode("utf-8"),
            value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8")
        )

        # Load ML Artifacts
        from app.model_snapshot import load_snapshot
        self.ml_model, self.metadata, self.model_identity = load_snapshot("ml_features")
        self.feature_cols = self.metadata["feature_cols"]

        # Try to load SHAP explainer
        explainer_path = os.path.join("app", "ml_features", "shap_explainer.pkl")
        self.explainer = None
        if os.path.exists(explainer_path):
            try:
                self.explainer = joblib.load(explainer_path)
            except Exception:
                pass

        print(f"[INIT] Consumer ready with {len(self.feature_cols)} ML features!\n")

    def score_single_transaction(self, txn_dict, db):
        """
        Executes Rule Engine + XGBoost inference on a single transaction.
        """
        txn = TransactionPayload(**txn_dict)
        txn_time = txn.transaction_date or datetime.now()

        # 1. Rule Engine evaluation
        tot, max_rule_score, risk_level, current_velocity, triggered_rules, observations = (
            rule_engine.evaluate_transaction(db, txn, txn_time)
        )

        # 2. ML Champion evaluation
        model_version = None
        ml_score = 0.0
        ml_explanation = []
        ml_narrative = "Explainability skipped."

        if self.ml_model is not None and isinstance(observations, dict):
            try:
                flat_features = {
                    "amount": txn.amount,
                    "is_active_vpn": int(txn.is_active_vpn) if txn.is_active_vpn else 0,
                    "is_international": int(txn.is_international) if txn.is_international else 0,
                }
                ml_snapshot = observations.get("ml_features", {})
                flat_features.update(ml_snapshot)

                df_input = pd.DataFrame([flat_features])

                # Fill any missing feature columns with 0.0
                for col in self.feature_cols:
                    if col not in df_input.columns:
                        df_input[col] = 0.0

                X_input = df_input[self.feature_cols].astype(float)
                probs = self.ml_model.predict_proba(X_input)
                ml_score = float(probs[0][1])
                model_version = self.model_identity

                # SHAP Explanation if available
                if self.explainer:
                    try:
                        from ml_features.shap_explainer import generate_explanation
                        ml_explanation, ml_narrative = generate_explanation(
                            self.explainer, X_input, self.feature_cols, ml_score, DECISION_THRESHOLD
                        )
                    except Exception:
                        pass
            except Exception as e:
                print(f"[WARN] ML evaluation error: {e}")

        # 3. Final Decision Logic
        norm_rule_score = min(max_rule_score / 100.0, 1.0) if max_rule_score > 1.0 else max_rule_score
        unified_score = round(max(norm_rule_score, ml_score), 4)

        if max_rule_score >= 100 or unified_score >= 0.70:
            final_action = "BLOCK"
            final_risk = "HIGH"
        elif unified_score >= DECISION_THRESHOLD:
            final_action = "REVIEW"
            final_risk = "MEDIUM"
        else:
            final_action = "ALLOW"
            final_risk = "LOW"

        result = {
            "model_version": model_version,
            "transaction_id": txn_dict.get("transaction_id", "N/A"),
            "customer_id": txn.customer_id,
            "amount": txn.amount,
            "merchant_category": txn.merchant_category,
            "max_rule_score": max_rule_score,
            "ml_fraud_score": round(ml_score, 4),
            "unified_score": unified_score,
            "final_action": final_action,
            "final_risk": final_risk,
            "triggered_rules": [r.get("rule_name") if isinstance(r, dict) else str(r) for r in triggered_rules],
            "ml_narrative": ml_narrative,
            "scored_at": datetime.now().isoformat()
        }

        # 4. Save to Database for audit trail
        try:
            db_score = models.TransactionScore(
                customer_id=txn.customer_id,
                amount=txn.amount,
                merchant=txn_dict.get("merchant", f"Merchant_{txn.txn_type}"),
                txn_type=txn.txn_type,
                merchant_category=txn.merchant_category,
                transaction_date=txn_time,
                is_active_vpn=txn.is_active_vpn,
                is_international=txn.is_international,
                observations=observations,
                results=result,
                velocity_30m_count=current_velocity,
                final_score=unified_score
            )
            db.add(db_score)
            db.commit()
            queue_score(db_score)
        except Exception as e:
            db.rollback()

        return result

    def start_consuming(self, max_messages=None):
        """
        Listens to Kafka and processes transactions.
        """
        print(f"[LISTENING] Polling messages from '{RAW_TOPIC}'...")
        processed_count = 0
        db = SessionLocal()

        try:
            for message in self.consumer:
                txn_data = message.value
                partition = message.partition
                offset = message.offset

                # Score the transaction
                result = self.score_single_transaction(txn_data, db)
                processed_count += 1

                # Emit downstream to 'transactions.scored'
                self.producer.send(
                    SCORED_TOPIC,
                    key=str(result["customer_id"]),
                    value=result
                )

                # If high risk or review, also emit to 'transactions.alerts'
                if result["final_action"] in ("BLOCK", "REVIEW"):
                    self.producer.send(
                        ALERTS_TOPIC,
                        key=str(result["customer_id"]),
                        value=result
                    )

                # Pretty print status to console
                action_tag = f"[{result['final_action']}]"
                print(
                    f"-> [P{partition}:Off{offset}] "
                    f"Cust #{result['customer_id']:<5} | "
                    f"Amt: Rs {result['amount']:>8.2f} | "
                    f"Rule: {result['max_rule_score']:>3.0f} | "
                    f"ML: {result['ml_fraud_score']:.4f} | "
                    f"Final: {result['unified_score']:.4f} | "
                    f"{action_tag:<8} | "
                    f"Rules: {result['triggered_rules']}"
                )

                if max_messages and processed_count >= max_messages:
                    print(f"\n[DONE] Processed target {max_messages} messages.")
                    break

        except KeyboardInterrupt:
            print("\n[STOP] Stopping consumer loop...")
        finally:
            db.close()
            self.producer.flush()
            print(f"[SUMMARY] Total transactions evaluated by Kafka Consumer: {processed_count}")

    def close(self):
        self.consumer.close()
        self.producer.close()
        print("[CLOSED] Kafka Consumer & Producer shut down.")

if __name__ == "__main__":
    consumer = ScoringConsumer()
    try:
        # Read available messages from Kafka and score them
        consumer.start_consuming()
    finally:
        consumer.close()
