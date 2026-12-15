"""Check the four configured rule definitions against scoring-time profile inputs."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest

from json_logic import jsonLogic
from ml_features.point_in_time import transaction_features
from rules.hard_rules import combine_scores
from rules.rule_engine import profile_rule_inputs


class RuleInputsTest(unittest.TestCase):
    rules = {name: (logic, params) for name, logic, params, _ in
             json.loads((Path(__file__).resolve().parents[1] / "docs/evaluation/rules.json").read_text())}

    def matches(self, name, snapshot, amount):
        logic, params = self.rules[name]
        return bool(jsonLogic(logic, dict(profile_rule_inputs(snapshot), amount=amount, parameters=params)))

    def test_spend_and_dormancy(self):
        for rule, key, boundary in [
            ("High_30D_Average_Spend", "last30days_amount_avg", 50000),
            ("High_7D_Total_Spend", "last7days_amount_sum", 15000),
        ]:
            with self.subTest(rule=rule):
                self.assertTrue(self.matches(rule, {key: boundary + 1}, 100))
                self.assertFalse(self.matches(rule, {key: boundary}, 100))
        name = "Dormant_High_Value_Transaction"
        self.assertTrue(self.matches(name, {"last30days_txn_count": 0}, 1000))
        for snap in [{}, {"last30days_txn_count": None}, {"last30days_txn_count": 1}]:
            self.assertFalse(self.matches(name, snap, 1000))
        self.assertFalse(self.matches(name, {"last30days_txn_count": 0}, 999))

    def test_full_precision_ranking(self):
        self.assertGreater(combine_scores(0.300049, 0, False, 0.30),
                           combine_scores(0.300011, 0, False, 0.30))
        self.assertEqual(combine_scores(0.14999, 60, False, 0.30), 0.14999)
        self.assertEqual(combine_scores(0.15, 60, False, 0.30), 0.6)
        self.assertEqual(combine_scores(0.10, 60, True, 0.30), 0.6)

    def test_hour_window(self):
        moment = datetime(2026, 12, 12, 12)
        # The extra payment at the exact left edge brings the total to six, including the current one.
        for offset, expected in [(timedelta(hours=1), 6), (timedelta(hours=1, microseconds=1), 5)]:
            dates = [moment-offset] + [moment-timedelta(minutes=i) for i in (4,3,2,1)] + [moment]
            rows = [SimpleNamespace(amount=10, merchant_category="Retail") for _ in dates]
            snap = transaction_features(rows, dates, moment, 50001, "Retail", [])
            self.assertEqual(snap["txn_count_1hr"], expected)
            rule = "Amount greater than 50000 within 1 hr"
            self.assertEqual(self.matches(rule, snap, 50001), expected == 6)
            self.assertFalse(self.matches(rule, snap, 50000))


if __name__ == "__main__":
    unittest.main()
