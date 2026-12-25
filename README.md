# Risk Netra AI

Risk Netra AI scores payments with XGBoost and configurable fraud rules. Analysts use a Streamlit dashboard to inspect transactions, review cases, adjust rules and manage models. PostgreSQL stores transaction history, scoring decisions and analyst feedback.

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

1. The payment gateway forwards an authenticated request to FastAPI. The rule engine reads active PostgreSQL rules and builds a snapshot of customer history, transaction velocity and spending patterns.
2. XGBoost scores the snapshot using the feature order in the model metadata. The API also generates SHAP explanations when available.
3. The [hybrid policy](rules/hard_rules.py) takes the higher score when a hard rule matches, a raw rule impact reaches 80, or a normalized rule score of at least 0.30 has ML support of at least 0.15. Otherwise it uses the ML score.
4. The API blocks payments at a final score of 0.70, at 0.50 with a hard match, or at a raw rule impact of 100 or higher. Remaining scores of at least 0.30 go to review. Lower scores pass.
5. The dashboard records analyst decisions and case reopens. Training uses historical labels and eligible confirmed reviews. Unresolved transactions can still contribute to customer history.

The separate [Kafka consumer](services/kafka_consumer.py) uses the higher of the normalized rule score and the ML score, rounded to four decimals. Its decisions can differ from the HTTP API.

## Project structure

| Path | Purpose |
|---|---|
| [app/](app/) | FastAPI routes, database models, email polling, feature builds, model snapshots, training worker and XGBoost training |
| [UI/](UI/) | Dashboard authentication, review storage, email verification and six pages for live activity, customer history, cases, rules, artifacts and models |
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

## Local setup

Use Docker Compose, Git, Bash or Git Bash, OpenSSL and a Tailscale account. The Compose file includes development database credentials. Keep local email credentials in the ignored `app/.env` file.

### Clone and start the core services
```bash
git clone https://github.com/Vivek2005-sys/Risk-Netra-AI-Enterprise-Real-Time-Fraud-Prevention-Explainable-AI.git
cd Risk-Netra-AI-Enterprise-Real-Time-Fraud-Prevention-Explainable-AI

# First deployment: generate a payment credential (Bash or Git Bash with OpenSSL).
# Keep the generated password private. Existing credentials are reused.
mkdir -p .local-secrets
umask 077
test -s .local-secrets/payment-password || openssl rand -hex 36 > .local-secrets/payment-password
printf 'payment:%s\n' "$(openssl passwd -6 -stdin < .local-secrets/payment-password)" > .local-secrets/payment.htpasswd

chmod 700 .local-secrets
chmod 644 .local-secrets/payment.htpasswd

# For email verification, set SENDER_EMAIL and SENDER_PASSWORD in app/.env after copying.
cp -n app/.env.example app/.env
docker compose up -d --build db api training-worker dashboard dashboard-vpn payment-gateway mlflow
docker compose ps
```

Wait for the API to create the application tables. Check the internal health endpoint from the API container.

```bash
docker compose exec api python -c "from urllib.request import urlopen; print(urlopen('http://127.0.0.1:8000/').read())"
```

On a fresh database, load starter rules with `docker compose exec api python scripts/migrate_rules.py`. **This replaces existing rules.** The dashboard initializes its authentication schema when opened. Register an analyst account there. Historical transactions and the benchmark database are separate from the included demo CSVs.

### Connect and score a payment

Run `docker compose logs dashboard-vpn` and follow the Tailscale sign-in link on first use. From a device on the same network with MagicDNS, open [the dashboard](http://risknetra-dashboard:8501). The gateway accepts only authenticated `POST /score` requests. Use the password in `.local-secrets/payment-password` when prompted.

```bash
curl -u payment -H 'Content-Type: application/json' \
  -d '{"customer_id":6012,"amount":75000,"txn_type":"UPI","merchant":"Demo Shop","merchant_category":"Luxury Goods","is_active_vpn":true,"is_international":false}' \
  http://risknetra-dashboard:8000/score
```

Use a customer ID from your database. The response includes `final_score`, `results.final_action`, `results.ml_fraud_score`, `results.max_rule_score`, triggered rules, model version and explanation fields. The Postman collection also includes internal API routes that the gateway does not expose.

### Optional services

- **Airflow** requires a separate `airflow_db` database, schema migration and an Airflow user. On a new database volume, run the following once.

```bash
docker compose exec db createdb -U fraud_user airflow_db
docker compose run --rm airflow-webserver airflow db migrate
docker compose run --rm airflow-webserver airflow users create --username admin --firstname Local --lastname Admin --role Admin --email admin@example.com
docker compose up -d airflow-webserver airflow-scheduler airflow-task-logs
```

- **Redpanda** starts with `docker compose up -d kafka`. The Python clients under `services/` run separately and require `kafka-python` and access to the broker.
- **Container logs** start with `docker compose up -d log-reader log-viewer`.

| Service | Address |
|---|---|
| PostgreSQL | `127.0.0.1:5433` on the host, `db:5432` inside Compose |
| MLflow | http://127.0.0.1:5000 |
| Airflow | http://127.0.0.1:8080 |
| Redpanda | `kafka:29092` inside Compose |
| Dozzle | http://127.0.0.1:8888 |

### Monitoring logs

Open [Dozzle on the Docker host](http://127.0.0.1:8888) and select a project container. For Airflow task attempts select `airflow-task-logs`; the `task_file` field identifies the DAG, run, task and attempt. The original task files also remain in the Airflow logs volume. Dozzle shows logs retained by Docker. Container recreation can remove earlier container output.

Run the following from the project directory in PowerShell:

```powershell
docker compose logs --follow --since 10m --timestamps payment-gateway api
docker compose logs --follow --tail 100 training-worker airflow-scheduler airflow-task-logs
docker compose logs --since 1h api | Select-String 'ERROR|Traceback|status=5'
```

To trace one payment request, copy `X-Request-ID` from its Postman response headers and search for it in Dozzle or run:

```powershell
docker compose logs --since 1h payment-gateway api | Select-String -SimpleMatch '<request-id>'
```
