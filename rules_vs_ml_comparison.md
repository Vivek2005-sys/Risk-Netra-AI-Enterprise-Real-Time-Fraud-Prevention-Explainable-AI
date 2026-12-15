# Rules, XGBoost and hybrid scoring

The corrected replay used **306,369 matched transactions**, including **1,337 labeled frauds**. A separate XGBoost model trained on 1,225,750 earlier rows, including 4,644 frauds. The replay used 23 features and 12 frozen rules. The test window ran from July 22 through October 3, 2026. The evaluator excluded 75 unmatched feature rows and left 75 raw rows unmatched.

## Which transactions cross the alert threshold?

Scores of 0.30 or higher count as alerts. This combines review and block decisions.

| Policy | Caught | Missed | False alerts | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Rules | 638 | 699 | 71,460 | 0.88% | 47.72% |
| XGBoost | 1,310 | 27 | 72 | 94.79% | 97.98% |
| Naive maximum | 1,329 | 8 | 71,513 | 1.82% | 99.40% |
| Hybrid | 1,313 | 24 | 329 | 79.96% | 98.20% |
| Hybrid with international rule gated | 1,313 | 24 | 182 | 87.83% | 98.20% |

Compared with XGBoost alone, the hybrid caught **3 more frauds** and generated **257 more false alerts**. Requiring an ML score of at least 0.15 for the international limit removed 147 of those false alerts without losing a detection in this sample. That variant is an offline experiment.

## What if analysts can review only 1,532 transactions?

Each policy ranks the entire test period by descending score. Ties use ascending timestamp and transaction ID. The queue includes exactly 1,532 transactions even when fewer cross 0.30.

| Policy | Caught | Missed | False alerts | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Rules | 23 | 1,314 | 1,509 | 1.50% | 1.72% |
| XGBoost | 1,326 | 11 | 206 | 86.55% | 99.18% |
| Naive maximum | 1,303 | 34 | 229 | 85.05% | 97.46% |
| Hybrid | 1,304 | 33 | 228 | 85.12% | 97.53% |
| Hybrid with international rule gated | 1,318 | 19 | 214 | 86.03% | 98.58% |

XGBoost caught **22 more frauds** than the standard hybrid at equal capacity. Rules produce many tied scores, so the tie order matters. A queue reset every day could yield different results.

## Policy definitions

- **Rules** uses the strongest normalized rule impact.
- **XGBoost** uses the model probability.
- **Naive maximum** always takes the higher of those two scores.
- **Hybrid** uses the higher score for hard matches, raw rule impacts of at least 80, or a rule score of at least 0.30 supported by an ML score of at least 0.15. Otherwise it uses the ML score.
- **Gated variant** removes the international high-limit match below 0.15 ML probability before applying the hybrid logic.

The project includes synthetic data. These retrospective results measure the saved benchmark and cannot establish live performance. The older 500-row demonstration and the archived 20-feature replay use different samples.

[Corrected counts](docs/evaluation/corrected_results.json) | [Replay code](docs/evaluation/evaluate_corrected.py) | [Scoring policy](rules/hard_rules.py) | [Model comparison](model_performance.md)
