from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Artifact
from ml_features.point_in_time import transaction_features


def get_observation_snapshot(db: Session, customer_id: int, current_amount: float, current_merchant: str, txn_time):
    artifacts = db.query(Artifact).all()
    hours = max([90 * 24] + [a.lookback_hours for a in artifacts])
    query = text("""
        SELECT amount, merchant, merchant_category, is_active_vpn, is_international, transaction_date
        FROM transactions
        WHERE customer_id = :customer AND transaction_date >= :start AND transaction_date < :moment
        UNION ALL
        SELECT amount, merchant, merchant_category, is_active_vpn, is_international, transaction_date
        FROM transaction_scores
        WHERE customer_id = :customer AND transaction_date >= :start AND transaction_date < :moment
        ORDER BY transaction_date
    """)
    history = db.execute(query, dict(customer=customer_id, start=txn_time - timedelta(hours=hours),
                                     moment=txn_time)).fetchall()
    dates = [r.transaction_date for r in history]
    return transaction_features(history, dates, txn_time, current_amount, current_merchant, artifacts)
