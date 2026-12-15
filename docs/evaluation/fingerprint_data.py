"""Fingerprint the ordered benchmark inputs so a later replay can detect changed data."""
import hashlib
import os

import psycopg2

from eval import DEFAULT_DB, END


class DigestWriter:
    def __init__(self):
        self.digest = hashlib.sha256()

    def write(self, block):
        self.digest.update(block)


def main():
    url = os.environ.get("DATABASE_URL", DEFAULT_DB).replace("postgresql+psycopg2:", "postgresql:")
    sink = DigestWriter()
    with psycopg2.connect(url) as db, db.cursor() as cur:
        db.set_session(readonly=True, isolation_level="REPEATABLE READ")
        query = cur.mogrify("""COPY (
            SELECT tf.*, t.txn_type, t.merchant
            FROM training_features tf LEFT JOIN transactions t ON tf.transaction_id=t.id
            WHERE tf.transaction_date <= %s ORDER BY tf.transaction_date, tf.transaction_id
        ) TO STDOUT (FORMAT BINARY)""", (END,))
        cur.copy_expert(query, sink)
    print(sink.digest.hexdigest())


if __name__ == "__main__":
    main()
