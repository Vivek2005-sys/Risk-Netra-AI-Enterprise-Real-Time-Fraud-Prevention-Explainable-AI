from sqlalchemy import text


def record_decision(conn, case_id, expected_status, expected_review, outcome, reviewer_id, reason):
    status = conn.execute(text("""
        SELECT COALESCE(status, 'OPEN') FROM transaction_scores
        WHERE id = :id FOR UPDATE
    """), {"id": case_id}).scalar_one()
    latest = conn.execute(text("""
        SELECT max(id) FROM transaction_reviews WHERE transaction_score_id = :id
    """), {"id": case_id}).scalar()
    if status != expected_status or latest != expected_review:
        return False
    if outcome:
        inserted = conn.execute(text("""
            INSERT INTO transaction_reviews (transaction_score_id, outcome, reviewed_by, reviewer_id, reviewer_email, reason)
            SELECT :id, :outcome, name, id, email, :reason FROM dashboard_users WHERE id=:reviewer
        """), {"id": case_id, "outcome": outcome, "reviewer": reviewer_id, "reason": reason.strip()})
        if inserted.rowcount != 1:
            raise ValueError("Signed-in account is unavailable")
    else:
        conn.execute(text("INSERT INTO case_reopens(transaction_score_id, reviewer_id) VALUES (:id, :reviewer)"),
                     {"id": case_id, "reviewer": reviewer_id})
    conn.execute(text("UPDATE transaction_scores SET status = :status WHERE id = :id"),
                 {"id": case_id, "status": "CLOSED" if outcome else "OPEN"})
    return True
