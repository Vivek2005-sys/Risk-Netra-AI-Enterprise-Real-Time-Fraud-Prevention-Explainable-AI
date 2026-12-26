# Risk Netra AI

Score payments with XGBoost and configurable rules, inspect flagged transactions and manage investigations in Streamlit.

[Try the hosted dashboard](https://fraudshield-hybrid.streamlit.app/) · [Model comparison](model_performance.md) · [Rules vs. ML](rules_vs_ml_comparison.md)

## Run locally with Docker

Install Docker Desktop or Docker Engine with Compose v2 and start it in Linux container mode. Download or clone this repository, open a terminal in its root and run:

```bash
docker compose -f local.yml up -d --build
```

The first run generates a full year of payments and computes features before starting the dashboard. Allow several minutes or longer depending on your hardware. Follow progress in a second terminal with `docker compose -f local.yml logs -f seed`.

Open **[localhost:8501](http://localhost:8501)**, select **Create account** and sign in. The first account on a fresh local database gets full analyst access to all six pages. Later registrations and **Continue as Demo User** have read-only access.

| Service | Local address |
|---|---|
| Dashboard | http://localhost:8501 |
| FastAPI interactive docs | http://localhost:8000/docs |
| Airflow | http://localhost:8080 |
| MLflow | http://localhost:5000 |
| Container and Airflow logs | http://localhost:8888 |
| PostgreSQL / pgAdmin | Host `127.0.0.1`, port `5433`, database `fraud_db`, user `fraud_user` |
| Kafka-compatible Redpanda | `kafka:29092` inside Docker |

### Credentials and data

Each installation generates private database and Airflow credentials in Docker volumes. No environment files, VPN, cloud account or shared passwords are needed. To connect with pgAdmin or sign in to Airflow as `admin`, run the corresponding command privately.

```bash
# PostgreSQL
docker compose -f local.yml exec db cat /keys/password
# Airflow
docker compose -f local.yml exec airflow-webserver cat /private/admin
```

On a fresh database, the Python generators create 3,000 customer profiles and roughly 1.5 million synthetic payments, including fraud scenarios. Setup also loads 53 scored examples, 12 benchmark rules and three custom features. It computes features across the full history. Restarting preserves your data. The included XGBoost model is ready for inference. The training worker and Airflow DAGs are available locally. Enable the feature DAG before scheduling retraining. The complete private training database, reviewer identities, mail credentials and cloud connections stay on the original machine.

If you previously installed the 30,000-row version, stop it with `docker compose -f local.yml down`. Start a separate installation with `docker compose -p risk-netra-full -f local.yml up -d --build` and keep using `-p risk-netra-full` for that installation. The earlier database and accounts stay in their original volumes.

### Everyday commands

```bash
docker compose -f local.yml ps -a
docker compose -f local.yml logs --tail 50
docker compose -f local.yml down
```

Run the startup command again to resume. Docker volumes preserve accounts, database changes, model versions and experiments. Avoid `down -v` unless you intend to remove the installation's data and keys.

[Private deployment, VPN and Supabase setup](docs/deployment.md) · [Evaluation methods](docs/evaluation/README.md)

## Evaluation

The corrected offline replay covered **306,369 transactions** with **1,337 labeled frauds**. The benchmark uses historical project data, including synthetic examples, and a separately fitted 23-feature model.

| Policy | Fraud caught at 0.30 | False alerts at 0.30 | Fraud caught in 1,532 reviews |
|---|---:|---:|---:|
| Rules | 638 | 71,460 | 23 |
| XGBoost | 1,310 | 72 | 1,326 |
| Maximum of both scores | 1,329 | 71,513 | 1,303 |
| Hybrid | 1,313 | 329 | 1,304 |

At the fixed threshold, hybrid scoring caught three additional frauds over XGBoost at a cost of 257 extra false alerts. With a fixed number of reviews, XGBoost caught the most frauds. Live results depend on the model, rules and incoming transactions.

- [Rules vs. ML](rules_vs_ml_comparison.md) covers thresholds, review capacity and the experimental international rule.
- [Model comparison](model_performance.md) covers logistic regression, random forest, XGBoost and the version 6 model metadata.
- [Evaluation methods](docs/evaluation/README.md) includes reproduction steps and archived experiments.

## How a payment is scored

1. Send a payment to FastAPI through the local API docs or the private deployment's authenticated gateway. The rule engine reads active PostgreSQL rules and builds a snapshot of customer history, transaction velocity and spending patterns.
2. XGBoost scores the snapshot using the feature order in the model metadata. The API also generates SHAP explanations when available.
3. The [hybrid policy](rules/hard_rules.py) takes the higher score when a hard rule matches, a raw rule impact reaches 80, or a normalized rule score of at least 0.30 has ML support of at least 0.15. Otherwise it uses the ML score.
4. The API blocks payments at a final score of 0.70, at 0.50 with a hard match, or at a raw rule impact of 100 or higher. Remaining scores of at least 0.30 go to review. Lower scores pass.
5. The dashboard records analyst decisions and case reopens. Training uses historical labels and eligible confirmed reviews. Unresolved transactions can still contribute to customer history.

The separate [Kafka consumer](services/kafka_consumer.py) uses the higher of the normalized rule score and the ML score, rounded to four decimals. Its decisions can differ from the HTTP API.

## Project structure

| Path | Purpose |
|---|---|
| [app/](app/) | FastAPI routes, database models, email polling, feature builds, model snapshots, training worker and XGBoost training |
| [UI/](UI/) | Read-only public demo, analyst authentication, review storage, email verification and six pages for live activity, customer history, cases, rules, artifacts and models |
| [rules/](rules/) | Starter JSON rules, database rule evaluation and hybrid scoring |
| [ml_features/](ml_features/) | Point-in-time features, observations, SHAP, SQL, champion model and metadata |
| [model_training/](model_training/) | Exploratory analysis, model notebooks and archived artifacts |
| [dags/](dags/) | Daily feature build at midnight IST and Sunday retraining after feature verification |
| [services/](services/) | Kafka topic setup, producer, consumer and benchmark client |
| [scripts/](scripts/) | Demo generation, rule migration and regression tests |
| [test_data/](test_data/) | Payment scenarios and three-payer history with the required scoring fields |
| [vpn/](vpn/) and [monitoring/](monitoring/) | Tailscale forwarding, Nginx payment access, Docker log access and Airflow log collection |
| [docs/](docs/) and [eval.py](eval.py) | Project page, corrected evaluation, frozen rules and archived replay |
| [Dockerfile](Dockerfile), [Compose](docker-compose.yml), [dependencies](requirements.txt) | Container build, service configuration and Python packages |
| [.devcontainer/](.devcontainer/) | Development container settings |
| [Postman collection](Fraud%20Detection%20API.postman_collection.json) and [architecture whitepaper](System_Architecture_Whitepaper.pdf) | API examples and design background |
