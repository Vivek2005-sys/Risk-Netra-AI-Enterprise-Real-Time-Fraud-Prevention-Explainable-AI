# Fraud model comparison

## Archived notebook experiments

Each notebook reports an 80/20 split with 307,209 test rows and 1,371 frauds. The table uses each classifier's default predictions for the fraud class. Average precision (AP) comes from the predicted probabilities. The links point to the saved notebook outputs.

| Model | Precision | Recall | F1 | ROC AUC | AP |
|---|---:|---:|---:|---:|---:|
| [Logistic regression](model_training/baseline_model.ipynb) | 24.63% | 98.10% | 0.3937 | 0.9960 | 0.6299 |
| [Random forest](model_training/random_forest.ipynb) | 67.42% | 95.55% | 0.7906 | 0.9949 | 0.9574 |
| [XGBoost](model_training/xgboost_model.ipynb) | 84.03% | 93.29% | 0.8842 | 0.9996 | 0.9618 |

Logistic regression had the highest recall. XGBoost had the highest precision and F1, with 16.61 percentage points more precision and 2.26 points less recall than random forest. The random forest notebook also contains a separate XGBoost experiment. The table uses its random forest output and the dedicated XGBoost notebook.

## Checked-in XGBoost model

[Version 6 metadata](ml_features/model_metadata.json) records 23 features, 1,532,240 eligible rows, 5,986 frauds and 3 reviewed live records. The training run reported **ROC AUC 1.0000** (rounded) and **average precision 0.9927** (stored as `pr_auc`). A rounded AUC of 1.0000 does not imply zero classification errors.

The [training pipeline](app/train_xgboost.py) orders rows by transaction time, validates on the last 20%, then refits on all eligible rows. The metadata omits the confusion matrix, so precision, recall and F1 for this version cannot be recovered from those two summary metrics.

## Corrected policy benchmark

The [23-feature replay](rules_vs_ml_comparison.md) fitted a separate XGBoost model. At 0.30 it caught 1,310 of 1,337 frauds with 72 false alerts on 306,369 matched transactions. The notebook, version 6 validation and replay use different data or decision settings. Only the notebook table contains results for all three model families.
