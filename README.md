# Risk Netra AI

Risk Netra AI scores payments with XGBoost and configurable fraud rules. Analysts use a Streamlit dashboard to inspect transactions, review cases, adjust rules and manage models. PostgreSQL stores transaction history, scoring decisions and analyst feedback.

[**Open the Risk Netra dashboard**](https://fraudshield-hybrid.streamlit.app/) | [Run locally](#local-setup) | [Connect with pgAdmin](#connect-with-pgadmin)

Choose **Continue as Demo User** for instant access or **Create account** to register with a name, email and password of 12 to 256 characters. Both options provide read-only access to all six dashboard pages and the Model Performance report. Visitors can inspect 53 synthetic payments, flagged cases, the benchmark rules, feature definitions and saved model metadata. The sample scores come from a frozen replay with XGBoost version 6 and the benchmark rules. Signing out clears the demo session.

Analysts sign in to see the connected database, Investigation Desk, Rules, Feature Builder and Model Management. Existing analyst accounts retain access after the role migration. Only analysts can change rules or features, send verification emails or resolve cases.

## Deployment overview

```mermaid
flowchart LR
    Analyst --> Cloud[Streamlit Cloud dashboard]
    Cloud --> Hosted[Hosted PostgreSQL]
    Analyst --> VPN[Tailscale]
    VPN --> Dashboard[Local Streamlit dashboard]
    VPN --> Gateway[Payment gateway]
    Gateway --> API[FastAPI]
    Dashboard --> Local[(Local PostgreSQL)]
    API --> Local
    Engineer --> pgAdmin
    pgAdmin --> Local
    pgAdmin -. Authorized reader .-> Samples[Supabase demo schema]
```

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

## Local setup

For the full stack, use Python 3.11+, Docker Compose, Git, Bash or Git Bash, OpenSSL and a Tailscale account. For the public demo alone, run `python -m pip install -r UI/requirements.txt` followed in Bash by `RISK_NETRA_MODE=demo python -m streamlit run UI/main.py` from the repository root.

### Private configuration

For a fresh install, the setup script below generates two ignored files. Keep both private.

| Location | Setting | Purpose |
|---|---|---|
| `.env` | `POSTGRES_PASSWORD`, `AIRFLOW_SECRET_KEY` | Local PostgreSQL and Airflow secrets |
| `app/.env` | `DATABASE_URL` | Host scripts and notebooks. Compose supplies the internal database address to containers. |
| `app/.env` | `SENDER_EMAIL`, `SENDER_PASSWORD` | Optional email verification |
| `app/.env` | `SUPABASE_URL` | Optional private replication of transaction scores. Leave empty for a public demo. |
| Streamlit Secrets | `DEMO_DATABASE_URL` | Optional read-only connection to a dedicated synthetic dataset |

**Existing installations** should skip the generator. Set `POSTGRES_PASSWORD` in the root `.env` to the password of the existing `fraud_user` role and set `AIRFLOW_SECRET_KEY` to a private random value. For a password change, use `docker compose exec db psql -U fraud_user -d fraud_db`, run `\password fraud_user`, then update both local files and recreate the containers. Use a URL-safe password. Changing a Compose variable alone does not reset a password on an existing volume. Keep the host connection in `app/.env` and start notebooks from `model_training/`.

### Sync an existing dashboard sample

For a hosted copy of the analyst database, keep the full training history on the local machine. The target needs the application's existing `transactions`, `customers`, `rules`, `artifacts` and `transaction_scores` tables. Start local PostgreSQL, install the root dependencies and run this from the project root with the project reference and session pooler hostname from Supabase **Connect**.

```bash
python scripts/sync_dashboard.py --project PROJECT_REF --host SESSION_POOLER_HOST --enable-writer --setup-account
docker compose up -d --no-deps api
```

The script prompts privately for the database password. It initializes authentication and review tables, adds missing customer IDs with placeholder profiles, copies missing rules and checks the latest 2,500 local scores by ID. Existing cloud rows take precedence. Raw transactions, training features, local accounts and review histories stay local. The script checks the historical transaction count before committing.

- `--setup-account` prompts for a new analyst only when the hosted account table is empty. Point Streamlit's private `DATABASE_URL` at this database using its own application credentials.
- `--enable-writer` provisions a dedicated score writer when `SUPABASE_URL` is empty. Only the writer connection is saved in the ignored `app/.env`. Restart separately running Kafka consumers to load it.
- The API and Kafka consumer forward new scores after local commit. Forwarding is best effort. Rerun the script to fill recent gaps after an outage. The 2,500-row limit applies to each reconciliation scan. Cloud scores accumulate until you apply a separate retention policy.

### Connect with pgAdmin

For local database inspection only, clone the project and run `python scripts/setup_local.py` once, then `docker compose up -d --build db api`. Wait for the API to initialize its tables.

1. In pgAdmin choose **Servers > Register > Server**. Enter a name such as **Risk Netra Local**.
2. In **Connection**, use host `127.0.0.1`, port `5433`, maintenance database `fraud_db`, username `fraud_user` and the private `POSTGRES_PASSWORD` from the root `.env`.
3. Save and expand **Databases > fraud_db > Schemas > public > Tables**. Open the Query Tool and run the following query. A new installation starts with empty tables.

```sql
SELECT status, count(*) AS payments
FROM public.transaction_scores
GROUP BY status;
```

### Optional Supabase demo database

Use a separate Supabase project containing only synthetic data. Engineers can also use these steps with a dedicated local demo database.

1. As the database owner, run [demo.sql](docs/demo.sql) once in the SQL editor. It creates a private schema, an empty payments table and a read-only group role.
2. Connect pgAdmin using the project's **Connect** panel. Copy the session pooler host, port, database and username exactly as displayed. Use SSL and the project's CA certificate with **Verify-Full**. See the [Supabase pgAdmin guide](https://supabase.com/docs/guides/database/pgadmin).
3. In pgAdmin, right-click **demo > Tables > payments > Import/Export Data**. Import [history](test_data/three_payer_history.csv) and then [latest payments](test_data/three_payer_demo.csv) as CSV with header enabled. Verify `SELECT count(*) FROM demo.payments` returns 45.
4. In **Login/Group Roles**, create a separate login for each authorized engineer and one for the app. Set a unique private password, allow login and inheritance, and add membership in `demo_reader`. Leave administrative privileges disabled. Verify each login can select from `demo.payments` and lacks write access. Share connection details privately.
5. For a custom session pooler login use `<role>.<project-ref>` as the username. Use the app login only in Streamlit Secrets. Never use the owner password for the demo.

### Streamlit Community Cloud

Deploy branch `main` with entry point `UI/main.py`. Leave `RISK_NETRA_MODE` unset to use the original sign-in screen and six-page dashboard with existing analyst accounts. Configure `DATABASE_URL` under **App settings > Secrets** with a private SQLAlchemy PostgreSQL connection URL for the application database. The dashboard needs the application tables and permission to initialize the authentication schema. Public registration creates read-only viewer accounts. The private Docker deployment can bootstrap its first analyst. Subsequent self-registrations are viewers. Restrict that deployment to trusted users. Accounts belong to the database specified by `DATABASE_URL`. The VPN dashboard and Cloud share accounts only when both point to the same account database. Login initializes `dashboard_users` independently of the case review tables. The first launch requires permission to add the `is_analyst` column. Alternatively, run [auth_schema.sql](UI/auth_schema.sql) as the table owner first.

**First cloud account**. For an empty hosted account table, generate a random setup code locally. On Windows, the following PowerShell command copies the complete setting to the clipboard.

```powershell
python -c 'import secrets; print(secrets.token_hex(32))' | ForEach-Object { 'DASHBOARD_SETUP_CODE = "' + $_ + '"' } | Set-Clipboard
```

Append the setting at the top level of Streamlit Cloud Secrets, preserving `DATABASE_URL`. Save, then select **Set up first account**. Enter the code value without the quotes, your email, name and a new password of at least 12 characters. After registration, remove only the setup setting and sign in. The setup code works only while the account table is empty. Additional analysts require the database owner to grant the analyst role to a verified account.

For a separate read-only deployment, set `RISK_NETRA_MODE = "demo"` in Streamlit Secrets. This loads the bundled synthetic CSVs and saved benchmark. Optionally set `DEMO_DATABASE_URL` to the dedicated read-only connection described above.

[Streamlit deployment](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) | [Secrets management](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)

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

# For email verification, set SENDER_EMAIL and SENDER_PASSWORD in app/.env after setup.
python scripts/setup_local.py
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
