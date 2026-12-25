"""Best-effort forwarding after a local commit. Backfill can safely retry missed IDs."""
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import BoundedSemaphore

import psycopg2
from psycopg2.extras import Json


FIELDS = ("id", "customer_id", "amount", "merchant", "merchant_category", "transaction_date",
          "is_active_vpn", "is_international", "observations", "results", "velocity_30m_count",
          "final_score", "status", "txn_type")
INSERT_SCORE = "INSERT INTO public.transaction_scores (" + ", ".join(FIELDS) + ") VALUES %s ON CONFLICT DO NOTHING"
log = logging.getLogger(__name__)
pool = ThreadPoolExecutor(max_workers=2)
slots = BoundedSemaphore(100)


def score_values(row):
    values = dict(row)
    # Exclude embedded customer identity and contact details from the cloud feed.
    snapshot = values.get("observations") or {}
    values["observations"] = Json({key: snapshot[key] for key in
                                   ("ml_features", "velocity_features", "model_inputs") if key in snapshot})
    values["results"] = Json(values["results"])
    return tuple(values[key] for key in FIELDS)


def forward(url, values):
    try:
        with closing(psycopg2.connect(url, connect_timeout=5, sslmode="require")) as db:
            with db, db.cursor() as cur:
                cur.execute(INSERT_SCORE, (values,))
    except psycopg2.Error as exc:
        log.warning("Score forwarding failed (%s). Run dashboard backfill to retry.", exc.pgcode)
    finally:
        slots.release()


def queue_score(score):
    url = os.getenv("SUPABASE_URL")
    if not url:
        return
    if not slots.acquire(blocking=False):
        log.warning("Cloud queue full. Run dashboard backfill to retry.")
        return
    try:
        values = score_values({key: getattr(score, key) for key in FIELDS})
        pool.submit(forward, url, values)
    except Exception as exc:
        slots.release()
        log.warning("Unable to queue committed score (%s)", type(exc).__name__)
