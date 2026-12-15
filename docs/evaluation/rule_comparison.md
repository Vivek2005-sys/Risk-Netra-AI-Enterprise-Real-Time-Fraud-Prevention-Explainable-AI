# Rule-by-rule evaluation

The replay used the two frozen models, 12 frozen rules, 306,518 holdout transactions, 1,341 labeled frauds, threshold 0.30 and a retrospective queue of 1,532 alerts. Sorting and tie handling match the original benchmark. The program verifies the full hybrid and standalone model counts against the original results before publishing.

Each row first adds one rule to XGBoost with the hybrid's normal four-decimal rounding. This isolates the rule from score rounding. The last two columns show the incremental effect of restoring the rule when all other rules are already enabled. Positive queue change means more frauds in the same number of review slots. Overlapping rules make individual contributions non-additive. Matches include transactions XGBoost already detected.

## Fresh chronological model

| Rule | Matches | Labeled fraud among matches | Extra frauds at 0.30 alone | Extra false alerts alone | Queue frauds gained / displaced alone | Extra false alerts with other rules | Net queue frauds with other rules |
|---|---:|---:|---:|---:|---:|---:|---:|
| Amount greater than 50000 within 1 hr | 0 | 0 | 0 | 0 | 0 / 0 | 0 | +0 |
| Credit_Card_Or_Crypto_Risk | 378 | 378 | 0 | 0 | 0 / 0 | 0 | +0 |
| Dormant_High_Value_Transaction | 0 | 0 | 0 | 0 | 0 / 0 | 0 | +0 |
| High_30D_Average_Spend | 0 | 0 | 0 | 0 | 0 / 0 | 0 | +0 |
| High_7D_Total_Spend | 0 | 0 | 0 | 0 | 0 / 0 | 0 | +0 |
| High_Value_Risky_Category | 470 | 378 | 0 | 92 | 0 / 4 | 87 | -11 |
| High_Velocity_Window | 185 | 2 | 0 | 0 | 0 / 0 | 0 | +0 |
| International_High_Limit | 207 | 50 | 0 | 157 | 0 / 7 | 152 | -20 |
| Late_Night_Transaction | 63,850 | 269 | 0 | 0 | 0 / 0 | 0 | +0 |
| Night_Owl_VPN | 10,174 | 123 | 0 | 0 | 0 / 0 | 0 | +0 |
| Velocity_Amount | 398 | 378 | 0 | 20 | 0 / 0 | 20 | +0 |
| VPN_International_Mismatch | 2,426 | 39 | 0 | 0 | 0 / 0 | 0 | +0 |

Rounding alone gained 0 and displaced 3 frauds in the queue. With rounding held constant, the full rule set gained 0 and displaced 24.

## Archived model replay

| Rule | Matches | Labeled fraud among matches | Extra frauds at 0.30 alone | Extra false alerts alone | Queue frauds gained / displaced alone | Extra false alerts with other rules | Net queue frauds with other rules |
|---|---:|---:|---:|---:|---:|---:|---:|
| Amount greater than 50000 within 1 hr | 0 | 0 | 0 | 0 | 0 / 0 | 0 | +0 |
| Credit_Card_Or_Crypto_Risk | 378 | 378 | 0 | 0 | 0 / 0 | 0 | +0 |
| Dormant_High_Value_Transaction | 0 | 0 | 0 | 0 | 0 / 0 | 0 | +0 |
| High_30D_Average_Spend | 0 | 0 | 0 | 0 | 0 / 0 | 0 | +0 |
| High_7D_Total_Spend | 0 | 0 | 0 | 0 | 0 / 0 | 0 | +0 |
| High_Value_Risky_Category | 470 | 378 | 0 | 90 | 0 / 0 | 85 | -14 |
| High_Velocity_Window | 185 | 2 | 0 | 0 | 0 / 0 | 0 | +0 |
| International_High_Limit | 207 | 50 | 0 | 157 | 0 / 0 | 152 | -14 |
| Late_Night_Transaction | 63,850 | 269 | 3 | 0 | 0 / 0 | 0 | +0 |
| Night_Owl_VPN | 10,174 | 123 | 1 | 0 | 0 / 0 | 0 | +1 |
| Velocity_Amount | 398 | 378 | 0 | 20 | 0 / 0 | 20 | +0 |
| VPN_International_Mismatch | 2,426 | 39 | 0 | 0 | 0 / 0 | 0 | +0 |

Rounding alone gained 0 and displaced 0 frauds in the queue. With rounding held constant, the full rule set gained 0 and displaced 14.

## Feature corrections

A same-history check used five payments 20, 15, 2, 1 and 0 days before scoring. The two oldest payments had different categories and the last three shared a category. The batch and serving functions respectively produced 3 and 1 for seven-day category diversity, 2 and 1 for three-day distinct historical categories, and 42,096.29 and 8,145.87 minutes for gap volatility. The batch path counts its cold-start sentinel as a real gap. Align the history cutoff and timestamp ties, distinct-category operations, gap handling and aggregation definitions before rebuilding features. Preserve the feature vector and schema actually used for a decision so later backfills can be distinguished from formula discrepancies.

Reproduce the rule evaluation from the project root with `python -m docs.evaluation.compare_rules`. The full per-rule threshold and queue deltas are in [rule_ablation.json](rule_ablation.json).
