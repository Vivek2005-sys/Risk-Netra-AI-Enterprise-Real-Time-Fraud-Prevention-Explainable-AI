# Fraud detection evaluation

## Corrected 23-feature benchmark

Use the [policy comparison](../../rules_vs_ml_comparison.md) for the corrected results on 306,369 matched transactions. The [saved counts](corrected_results.json) include both the 0.30 threshold and the 1,532-slot queue. The [model report](../../model_performance.md) documents the separate training runs.

To repeat the replay, use a database with the corresponding historical transactions and corrected features, the Python dependencies in requirements.txt and the frozen rules. Set `DATABASE_URL` if the database differs from the default local Compose database. The frozen rule hash uses CRLF line endings. On an LF checkout, restore CRLF in this file before running the evaluator.

```bash
python -c "from pathlib import Path; p=Path('docs/evaluation/rules.json'); p.write_bytes(p.read_text().replace(chr(10),chr(13)+chr(10)).encode())"
python -m docs.evaluation.evaluate_corrected
```

The replay overwrites `corrected_results.json` and generates `corrected_holdout_model.ubj` locally. Git ignores this model. Its SHA-256 digest is recorded in the results. A different database snapshot can change the results.

## Archived 20-feature benchmark

The remaining sections and the [per-rule analysis](rule_comparison.md) describe the earlier 306,518-row evaluation. The feature audit describes the deployment at that time.

### Same threshold

A separate XGBoost benchmark model was fitted on 1,226,071 earlier transactions (4,648 frauds). The later window contained 306,518 transactions and 1,341 labeled frauds. All four policies used a score threshold of 0.30.

| Policy | Fraud caught | Fraud missed | False alerts | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Rules | 605 | 736 | 65,782 | 0.91% | 45.12% |
| XGBoost | 1,315 | 26 | 0 | 100.00% | 98.06% |
| Naive maximum | 1,319 | 22 | 65,782 | 1.97% | 98.36% |
| Hybrid | 1,315 | 26 | 264 | 83.28% | 98.06% |

### Same review budget

Each policy ranked the same window and received exactly 1,532 review slots (0.5%, rounded down). Equal scores were ordered by time, then transaction ID. This retrospective ranking measures queue quality across the whole period. A daily queue could produce different results.

| Policy | Fraud caught | Fraud missed | False alerts | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Rules | 23 | 1,318 | 1,509 | 1.50% | 1.72% |
| XGBoost | 1,339 | 2 | 193 | 87.40% | 99.85% |
| Naive maximum | 1,303 | 38 | 229 | 85.05% | 97.17% |
| Hybrid | 1,312 | 29 | 220 | 85.64% | 97.84% |

### Method and scope

- The test window runs from 2026-07-22 10:30:42.369589 through 2026-10-03 13:06:48.369589, inclusive, in database timestamp units. All training timestamps precede the first test timestamp. Transaction IDs are unique across the benchmark.
- The input is the project's historical training feature table. The project includes a synthetic transaction generator that assigns fraud labels. These labels and metrics have no independent bank validation.
- The isolated model uses the archived notebook's 20 historical features and XGBoost configuration. The running service uses a different feature schema. No benchmark model was promoted. The 12 active rules were captured at evaluation time and applied retrospectively.
- The replay warms velocity history using the earlier transactions. For 74 test rows (including two frauds), the raw transaction row was unavailable for the merchant and transaction-type lookup. These rows remain in all four comparisons.
- The rules produce discrete scores. The number tied at the budget boundary and how many were selected are in results.json. The reported feature-table performance does not establish the same recall on live traffic.

### Archived model replay

The archived notebook records 1,536,044 rows, compared with 1,532,589 in the current table. Historical training membership cannot be certified for the saved model. These threshold results document the replay and are separate from the independently fitted model above.

| Policy | Fraud caught | Fraud missed | False alerts | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Rules | 605 | 736 | 65,782 | 0.91% | 45.12% |
| XGBoost | 1,297 | 44 | 2 | 99.85% | 96.72% |
| Naive maximum | 1,307 | 34 | 65,782 | 1.95% | 97.46% |
| Hybrid | 1,300 | 41 | 264 | 83.12% | 96.94% |

### Serving feature audit

Of 1,998 historical scoring snapshots joined to batch rows by transaction ID, 26 included every field in the current 23-feature schema. All 26 had at least one numerical difference under absolute tolerance 0.01 and relative tolerance 0.000001. The comparison used the API's zero default for absent inputs, with missing-field counts also reported separately. Of the matched snapshots, 1,995 had no recorded model version and three identified version 2. The audit identifies historical discrepancies. It cannot quantify the score impact for deployed version 5. Definitions, schema changes, and history available when each transaction arrived need to be reconciled.

### Reproduce

From the project directory with the benchmark database available, run the following commands. Compare the first command's output to data.sha256. The evaluation uses the saved rules by default. Model and rule hashes, feature order, and full metrics are in results.json. The fitted benchmark artifact is holdout_model.ubj.

```powershell
python -m docs.evaluation.fingerprint_data
python eval.py
python -m docs.evaluation.check_feature_parity
```
