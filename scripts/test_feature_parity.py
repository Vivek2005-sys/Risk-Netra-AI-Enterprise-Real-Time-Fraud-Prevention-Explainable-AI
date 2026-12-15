"""Regression checks for training/serving parity with point-in-time history."""
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock

import pandas as pd

from app.compute_features import compute_batch
from ml_features.observations import get_observation_snapshot


class FeatureParityTest(TestCase):
    def test_time_windows_ties_and_artifacts(self):
        now = datetime(2026, 12, 11)
        # Both peers at day zero must see exactly the same prior history.
        days = [100, 90, 20, 7, 3, 1, 0, 0]
        categories = ["Old", "Old", "Old", "Boundary", "Retail", "Retail", "Retail", "Gaming"]
        rows = [dict(customer_id=1, transaction_date=now - timedelta(days=day),
                     amount=float(i + 1), merchant=f"Shop {i}", merchant_category=category,
                     is_active_vpn=(i == 4), is_international=(i == 5))
                for i, (day, category) in enumerate(zip(days, categories))]
        specs = [("last3days_" + key, 72, "COUNT") for key in
                 ["distinct_categories_count", "distinct_merchants_count", "vpn_txn_count", "international_txn_count"]]
        specs += [("amount_" + op.lower(), 72, op) for op in ["MAX", "MIN", "AVG", "SUM", "STD"]]
        specs.append(("last120days_txn_count", 120 * 24, "COUNT"))
        artifacts = pd.DataFrame(specs, columns=["name", "lookback_hours", "aggregation"])
        batch, _ = compute_batch(pd.DataFrame(rows[::-1]), artifacts, sorted(set(categories)))
        db = Mock()
        db.query.return_value.all.return_value = list(artifacts.itertuples(index=False))
        for row in rows:
            moment = row["transaction_date"]
            def fetch(query, params):
                self.assertEqual(params["start"], moment - timedelta(days=120))
                return Mock(fetchall=lambda: [SimpleNamespace(**r) for r in rows
                                             if params["start"] <= r["transaction_date"] < params["moment"]])
            db.execute.side_effect = fetch
            live = get_observation_snapshot(db, 1, row["amount"], row["merchant_category"], moment)
            stored = batch.loc[batch.amount == row["amount"]].iloc[0]
            self.assertEqual(live, {key: stored[key] for key in live})
        first = batch.loc[batch.amount == 1].iloc[0]
        self.assertEqual(first.minutes_since_last_txn_clean, 99999)
        self.assertEqual(first.amount_max, 0)
        self.assertEqual(batch.loc[batch.amount == 2, "gap_volatility_5tx_clean"].item(), 0)
        last = batch.loc[batch.amount == 7].iloc[0]
        self.assertEqual(last.last90days_txn_count, 5)
        self.assertEqual(last.last120days_txn_count, 6)
        self.assertEqual(last.last7days_txn_count, 3)
        self.assertEqual(last.merchant_diversity_7d, 2)
        self.assertEqual(last.last3days_distinct_categories_count, 1)
        self.assertEqual(last.last3days_distinct_merchants_count, 2)
        self.assertEqual(last.last3days_vpn_txn_count, 1)
        self.assertEqual(last.last3days_international_txn_count, 1)
        self.assertEqual(last.amount_min, 5)
        self.assertEqual(last.amount_max, 6)
        self.assertEqual(last.amount_std, 0.71)
        self.assertEqual(batch.loc[batch.amount == 8, "merchant_diversity_7d"].item(), 3)


if __name__ == "__main__":
    main()
