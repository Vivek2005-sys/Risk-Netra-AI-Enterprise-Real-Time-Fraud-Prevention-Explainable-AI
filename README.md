# FraudShield AI: Enterprise Real-Time Fraud Prevention & Explainable AI

[![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-009688?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.28+-FF4B4B?style=flat&logo=streamlit&logoColor=white)](https://streamlit.io)
[![Apache Airflow](https://img.shields.io/badge/Apache%20Airflow-2.8+-017CEE?style=flat&logo=apacheairflow&logoColor=white)](https://airflow.apache.org)
[![Apache Kafka](https://img.shields.io/badge/Kafka%20%2F%20Redpanda-Streaming-ED1C24?style=flat&logo=apachekafka&logoColor=white)](https://redpanda.com)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15-4169E1?style=flat&logo=postgresql&logoColor=white)](https://www.postgresql.org)
[![XGBoost](https://img.shields.io/badge/XGBoost-Champion%20Model-18534F?style=flat)](https://xgboost.readthedocs.io)

An enterprise-grade, high-throughput fraud prevention system that bridges the gap between deterministic regulatory rules and behavioural machine learning through **Corroborated Dual-Signal Arbitration**.

On a chronological holdout of **306,518 transactions**, standalone XGBoost caught **1,339 of 1,341 frauds** in a simulated queue of 1,532 reviews. The hybrid caught 1,312 at the same capacity. [Evaluation report](docs/evaluation/README.md)

---

## 🏛️ System Architecture

```
                       ┌─────────────────────────────────────────┐
                       │   Ingestion (HTTP REST / Kafka Topic)   │
                       └────────────────────┬────────────────────┘
                                            │
                     ┌──────────────────────┴──────────────────────┐
                     ▼                                             ▼
          ┌─────────────────────┐                       ┌─────────────────────┐
          │  Rule Engine (JSON) │                       │  XGBoost ML Engine  │
          │  - Velocity checks  │                       │  - 22 rolling feats │
          │  - Hard compliance  │                       │  - Behavioral drift │
          └──────────┬──────────┘                       └──────────┬──────────┘
                     │                                             │
                     └──────────────────────┬──────────────────────┘
                                            ▼
                         ┌─────────────────────────────────────┐
                         │  Corroborated Dual-Signal Arbitrator │
                         │  - Hard Rules: Reject immediately   │
                         │  - Soft Rules: Require ML >= 0.15   │
                         └──────────────────┬──────────────────┘
                                            │
                        ┌───────────────────┴───────────────────┐
                        ▼                                       ▼
             ┌─────────────────────┐                 ┌─────────────────────┐
             │   Streamlit Web UI  │                 │ PostgreSQL & Airflow│
             │   Case Mgmt / SHAP  │                 │ Continuous Learning │
             └─────────────────────┘                 └─────────────────────┘
```

---

## ⚡ Key Highlights & Innovations

1. **Corroborated Dual-Signal Arbitration**:
   * Traditional naive rule-fusions (`max(rule, ml)`) spike false positives because static heuristics (e.g. late-night shopping) trigger on thousands of innocent users.
   * FraudShield divides rules into **Hard Rules** (high velocity spikes, international AML limits) and **Soft Rules** (contextual warnings). Soft rules only escalate when corroborated by ML ($\text{score} \ge 0.15$), cutting false alarms from 65,782 to 264 at the 0.30 threshold on the historical benchmark.

2. **Sub-Millisecond Inference & SHAP Explainability**:
   * Sub-10ms end-to-end evaluation latency.
   * Integrated TreeSHAP waterfall feature contributions returned directly to fraud analysts.

3. **Continuous Retraining with Zero-Downtime Hot Swapping**:
   * Apache Airflow computes rolling profile features daily at 00:00 IST. Champion XGBoost retraining is scheduled for Sundays at 00:00 IST and waits for that morning's feature build to pass verification.
   * The Investigation Desk saves analyst identity, evidence, and outcome in `transaction_reviews`. Reopening removes the label from eligibility until the next resolution. Earlier reviews remain available for audit.
   * Training uses historical labels and the latest confirmed review on each closed live case. Unreviewed and inconclusive payments contribute to customer history only. MLflow records the number of reviewed live examples. Validation uses a chronological holdout before the deployment model is fitted on all eligible labels.

   * Atomic in-memory model hot-swap (`/reload_model`) without dropping open customer connections.

4. **Event-Driven Streaming Architecture**:
   * Full support for Kafka / Redpanda streaming producers and consumers for microsecond batching.

5. **Multi-Page Analyst Command Center**:
   * **Live Feed**: Real-time traffic radar, velocity surges, risk distributions.
   * **Customer History**: 7d / 14d / 30d / 90d spending profile analysis.
   * **Case Management**: Workflow queue to approve, reject, or request OTP/email verification.
   * **Rule Configurator**: Live no-code threshold tweaking without redeployment.
   * **Model Management**: Drift observability, feature importance curves, and confusion matrix reports.

---

## 📊 Benchmark & Evaluation Results (306,518 Test Transactions)

At a fixed score threshold of 0.30, the independently fitted benchmark model produced the following offline results.

| Policy | Precision | Recall | False alerts |
|---|---:|---:|---:|
| Rules | 0.91% | 45.12% | 65,782 |
| XGBoost | 100.00% | 98.06% | 0 |
| Naive maximum | 1.97% | 98.36% | 65,782 |
| Hybrid | 83.28% | 98.06% | 264 |

---

## 🛠️ Tech Stack

* **API & Scoring**: FastAPI, Uvicorn (ASGI), Pydantic
* **Machine Learning**: XGBoost, Scikit-Learn, SHAP, NumPy, Pandas
* **Database & Feature Store**: PostgreSQL 15, SQLAlchemy, Psycopg2
* **Data Streaming**: Apache Kafka / Redpanda, `kafka-python`
* **Pipelines & Orchestration**: Apache Airflow 2.8+ (LocalExecutor)
* **Frontend**: Streamlit multi-page dashboard, Plotly, Altair
* **Containerization**: Docker & Docker Compose

---

## 🚀 Quickstart & Setup

### Prerequisites
* [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed and running.
* At least 6GB RAM allocated to Docker.

### 1. Clone & Launch Stack
```bash
git clone https://github.com/Vivek2005-sys/Hybrid-ML-based-Fraud-Detection-system-.git
cd Hybrid-ML-based-Fraud-Detection-system-

# First deployment: generate a payment credential (Bash or Git Bash with OpenSSL).
# Keep the generated password private. Existing credentials are reused.
mkdir -p .local-secrets
umask 077
test -s .local-secrets/payment-password || openssl rand -hex 36 > .local-secrets/payment-password
printf 'payment:%s\n' "$(openssl passwd -6 -stdin < .local-secrets/payment-password)" > .local-secrets/payment.htpasswd

chmod 700 .local-secrets
chmod 644 .local-secrets/payment.htpasswd

# Start all containers in background
# For email verification, set SENDER_EMAIL and SENDER_PASSWORD in app/.env after copying.
cp -n app/.env.example app/.env
docker compose up -d
```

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

## 2. Verify Services
| Service | URL | Default Port |
|---|---|---|
| **Investigator UI** | VPN only: `http://risknetra-dashboard:8501` (Tailscale MagicDNS) | `8501` |
| **Payment API** | VPN only: `POST http://risknetra-dashboard:8000/score` (HTTP Basic user `payment`) | `8000` |
| **Airflow Webserver** | [http://localhost:8080](http://localhost:8080) | `8080` (airflow / airflow) |
| **MLflow** | Host only: `http://127.0.0.1:5000` | `5000` |
| **PostgreSQL** | Desktop pgAdmin: `127.0.0.1:5433`; Docker: `db:5432` | Host loopback / internal |
| **Kafka** | Docker network: `kafka:29092` | Internal |

---

## 📬 API Usage & Payload Specifications

### 1. Scoring a Transaction (`POST /score`)
```json
POST http://risknetra-dashboard:8000/score
Authorization: Basic <base64 of payment:password>
Content-Type: application/json

{
  "customer_id": 6012,
  "amount": 75000.0,
  "txn_type": "UPI",
  "merchant": "Luxury Jewelers",
  "merchant_category": "Luxury Goods",
  "is_active_vpn": true,
  "is_international": false,
  "transaction_date": "2026-11-29T02:30:00"
}
```

#### Sample Response:
```json
{
  "customer_id": 6012,
  "amount": 75000.0,
  "final_score": 0.88,
  "results": {
    "action": "BLOCK",
    "risk_level": "CRITICAL",
    "rule_score": 0.85,
    "ml_score": 0.89,
    "triggered_rules": [
      {
        "rule_id": "High_Value_Risky_Category",
        "rule_name": "High Value in High Risk Category",
        "score_impact": 0.85
      }
    ],
    "shap_contributions": {
      "amount": "+0.32",
      "is_active_vpn": "+0.18",
      "last7days_amount_sum": "+0.24"
    }
  }
}
```

### 2. Testing with Postman
A pre-built, updated Postman collection is included in the root directory:
* Import `Fraud Detection API.postman_collection.json` into Postman.
* Contains sample requests for **Health Checks**, **Customer CRUD**, **Transaction Scoring**, **Feature Precomputation**, and **Model Reloading**.

---

## 📂 Repository Structure

```text
├── app/                  # FastAPI scoring service, DB connector, and models
│   ├── main.py           # Core endpoints & corroborated dual-signal arbitrator
│   ├── compute_features.py # Feature store rolling window calculation
│   ├── train_xgboost.py  # Model continuous retraining pipeline
│   ├── database.py       # SQLAlchemy engine & pool management
│   └── models.py         # DB schema definitions
├── dags/                 # Apache Airflow scheduled workflows
│   ├── features_computation_dag.py # Daily 00:00 IST profile precomputation
│   └── fraud_retraining_dag.py     # Sunday 00:00 IST XGBoost retraining
├── services/             # Kafka / Redpanda streaming components
│   ├── kafka_producer.py # High-volume transaction stream generator
│   ├── kafka_consumer.py # Real-time event scoring pipeline
│   ├── create_topics.py  # Topic provisioning
│   └── run_benchmark.py  # Performance benchmarking script
├── rules/                # Deterministic JSON Logic rules
│   ├── rules.json        # Rule definitions & score impacts
│   └── rule_engine.py    # Sub-millisecond evaluation engine
├── ml_features/          # Champion model artifacts & metadata
│   ├── champion_model.pkl# Pre-trained production model
│   └── model_metadata.json# 22-feature production schema
├── UI/                   # Streamlit Multi-Page Analyst Workbench
│   ├── main.py           # System status & KPI overview
│   └── pages/            # Live Feed, History, Cases, Rules, Artifacts, Models
├── eval.py               # 306k test transaction evaluation script
├── docker-compose.yml    # Full stack container orchestration
└── Dockerfile            # Production FastAPI container specification
```

---

## 📜 License
This project is licensed under the MIT License. Developed for research and enterprise fraud prevention.
