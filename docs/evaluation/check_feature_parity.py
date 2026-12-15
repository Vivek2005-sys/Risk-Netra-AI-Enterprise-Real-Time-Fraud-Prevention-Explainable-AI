"""Compare saved scoring-time inputs with the batch feature row for the same transaction."""
import json
import math
import os
from collections import Counter

import psycopg2

from eval import DEFAULT_DB, OUTPUT, ROOT


def main():
    metadata = json.loads((ROOT / "ml_features/model_metadata.json").read_text())
    columns = metadata["feature_cols"]
    url = os.environ.get("DATABASE_URL", DEFAULT_DB).replace("postgresql+psycopg2:", "postgresql:")
    stats = {c: {"different": 0, "absent_at_serving": 0, "missing_in_batch": 0} for c in columns}
    different_rows = 0
    complete_rows = complete_different = 0
    versions = Counter()
    with psycopg2.connect(url) as db:
        db.set_session(readonly=True, isolation_level="REPEATABLE READ")
        with db.cursor() as cur:
            cur.execute("""SELECT s.id, s.amount, s.is_active_vpn, s.is_international,
                                  s.observations->'ml_features', to_jsonb(f), s.results->'model_version'->>'version'
                           FROM transaction_scores s JOIN features f ON s.id=f.transaction_score_id
                           WHERE s.observations->'ml_features' IS NOT NULL ORDER BY s.id""")
            rows = cur.fetchall()
    if len({r[0] for r in rows}) != len(rows) or not rows:
        raise ValueError("Expected distinct matched live scores")
    for _, amount, vpn, international, snapshot, batch, version in rows:
        versions[version or "unrecorded"] += 1
        live = dict(amount=amount, is_active_vpn=int(bool(vpn)), is_international=int(bool(international)))
        live.update(snapshot)
        different = False
        for c in columns:
            stats[c]["absent_at_serving"] += int(c not in live)
            if batch.get(c) is None:
                stats[c]["missing_in_batch"] += 1
                continue
            # The scorer fills absent columns with zero. Allow 0.01 for feature rounding.
            if not math.isclose(float(live.get(c, 0)), float(batch[c]), abs_tol=0.01, rel_tol=1e-6):
                stats[c]["different"] += 1
                different = True
        different_rows += int(different)
        if all(c in live for c in columns):
            complete_rows += 1
            complete_different += int(different)
    result = dict(matched_rows=len(rows), rows_with_numeric_difference=different_rows,
                  complete_rows=complete_rows, complete_rows_with_difference=complete_different,
                  recorded_model_versions=dict(versions), feature_schema_version=metadata.get("model_version"), features=stats)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "feature_parity.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
