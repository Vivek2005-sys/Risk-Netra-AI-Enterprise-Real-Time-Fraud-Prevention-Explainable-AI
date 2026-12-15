import json
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import func
from json_logic import jsonLogic
from app import models
from ml_features.observations import get_observation_snapshot

# Static RULES loading removed - rules are now dynamically loaded from DB per transaction

def profile_rule_inputs(snapshot):
    aliases = {
        "p30d_avg_amount": "last30days_amount_avg",
        "p7d_sum_amount": "last7days_amount_sum",
        "p30d_txn_count": "last30days_txn_count",
        "txn_count_1hr": "txn_count_1hr",
    }
    return {rule_key: snapshot[key] for rule_key, key in aliases.items() if snapshot.get(key) is not None}


def evaluate_transaction(db: Session, txn, txn_time: datetime):
    # Dynamically fetch active rules from database
    from app.models import Rule
    active_rules = db.query(Rule).filter(Rule.is_active == True).all()
    
    total_score = 0.0
    max_rule_score = 0.0
    triggered_rules = []
    
   # 1. Build the Context (Feature Extraction) - Anchored Burst Window
    
    # Find the exact transaction that started the most recent sequence
    anchor_txn = db.query(models.TransactionScore).filter(
        models.TransactionScore.customer_id == txn.customer_id,
        models.TransactionScore.transaction_date < txn_time,
        models.TransactionScore.velocity_30m_count == 1
    ).order_by(models.TransactionScore.transaction_date.desc()).first()

    # Check if the current transaction is within 30 minutes of that specific anchor
    if anchor_txn and txn_time <= anchor_txn.transaction_date + timedelta(minutes=30):
        window_start = anchor_txn.transaction_date
    else:
        # The 30-minute timer expired! Start a brand new window.
        window_start = txn_time

    # Count the transactions strictly inside this specific window
    recent_txns = db.query(models.TransactionScore).filter(
        models.TransactionScore.customer_id == txn.customer_id,
        models.TransactionScore.transaction_date >= window_start,
        models.TransactionScore.transaction_date < txn_time 
    )
    
    recent_txn_count = recent_txns.count()
    past_amount = db.query(func.sum(models.TransactionScore.amount)).filter(
        models.TransactionScore.customer_id == txn.customer_id,
        models.TransactionScore.transaction_date >= window_start,
        models.TransactionScore.transaction_date < txn_time
    ).scalar() or 0.0

    current_velocity = recent_txn_count + 1
    total_amount_30m = past_amount + txn.amount

    # <-- NEW FEATURE EXTRACTION: Personal Baseline Calculation -->
    # Get the total number of transactions made by the customer prior to this one
    prior_txn_count = db.query(models.TransactionScore).filter(
        models.TransactionScore.customer_id == txn.customer_id,
        models.TransactionScore.transaction_date < txn_time
    ).count()

    # Calculate average 30m velocity baseline
    avg_txn_count_30m_baseline = 1.0  # Default safe baseline to avoid division by zero
    
    if prior_txn_count > 0:
        # Find the very first time this customer ever made a transaction
        first_txn_date = db.query(func.min(models.TransactionScore.transaction_date)).filter(
            models.TransactionScore.customer_id == txn.customer_id
        ).scalar()
        
        if first_txn_date:
            # Calculate total minutes between their first transaction and now
            total_minutes_active = (txn_time - first_txn_date).total_seconds() / 60.0
            # Calculate how many 30-minute windows they have been active for (min 1 window)
            total_30m_windows = max(total_minutes_active / 30.0, 1.0)
            # Divide total transactions by total windows to get their typical pace
            avg_txn_count_30m_baseline = prior_txn_count / total_30m_windows
    # =========================================================================

    # Fetch the customer details for the observations payload
    customer = db.query(models.Customer).filter(models.Customer.id == txn.customer_id).first()
  
    
    customer_data = {}
    if customer:
        customer_data = {
            "first_name": customer.first_name,
            "last_name": customer.last_name,
            "email": customer.email,
            "city": getattr(customer, "city", None),
            "state": getattr(customer, "state", None),
            "phone_number": getattr(customer, "phone_number", None)
        }

    # <-- NEW: Fetch real-time ML feature snapshot in milliseconds -->
    ml_snapshot = get_observation_snapshot(
        db=db,
        customer_id=txn.customer_id,
        current_amount=txn.amount,
        current_merchant=txn.merchant_category,
        txn_time=txn_time
    )

    # Build the Context for JSON Rules AND the Observations Payload
    rule_context = {
        **profile_rule_inputs(ml_snapshot),
        # Raw Transaction Payload
        "amount": txn.amount,
        "txn_type": getattr(txn, "txn_type", "Card"),
        "merchant": getattr(txn, "merchant", "Unknown"),
        "merchant_category": getattr(txn, "merchant_category", "Retail"),
        "is_active_vpn": bool(getattr(txn, "is_active_vpn", False)),
        "is_international": bool(getattr(txn, "is_international", False)),
        "hour": txn_time.hour,
        "txn_count_30m": current_velocity,
        "total_amount_30m": total_amount_30m,
        "prior_txn_count": prior_txn_count,
        "avg_txn_count_30m_baseline": avg_txn_count_30m_baseline,

        # Raw Customer Master Profile
        "customer": customer_data,
        "customer_persona_type": customer_data.get("persona_type", ""),
        "customer_usual_login_device": customer_data.get("usual_login_device", ""),
        "customer_primary_city": customer_data.get("primary_city", ""),
    }

    # <-- NEW: Build the final Drona Pay style observations dictionary -->
    observations = {
        "customer": customer_data,
        "velocity_features": {
            "txn_count_30m": current_velocity,
            "total_amount_30m": total_amount_30m,
            "prior_txn_count": prior_txn_count,                           # <-- NEW
            "avg_txn_count_30m_baseline": round(avg_txn_count_30m_baseline, 2)  # <-- NEW
            
        },
        "ml_features": ml_snapshot
    }



    # 2. Evaluate Context Against JSON Rules
    for rule in active_rules:
        try:
            # Inject dynamic rule parameters into context for evaluation
            rule_context["parameters"] = rule.parameters
            
            rule_logic = rule.logic
            if jsonLogic(rule_logic, rule_context):
                score_impact = rule.score_impact
                total_score += score_impact
                
                # Update the max_rule_score if this rule is higher
                if score_impact > max_rule_score:
                    max_rule_score = score_impact
                
                triggered_rules.append({
                    "rule_id": rule.id, 
                    "rule_name": rule.rule_name, 
                    "score_impact": score_impact, 
                    "description": rule.description
                })
        except Exception as e:
            print(f"Error evaluating rule {rule.rule_name}: {e}")

    # 3. Determine Final Risk Classification
    if total_score >= 60:
        risk_level = "CRITICAL - BLOCK"
    elif total_score >= 30:
        risk_level = "MEDIUM - FLAG"
    else:
        risk_level = "LOW - ALLOW"

    return total_score, max_rule_score, risk_level, current_velocity, triggered_rules, observations