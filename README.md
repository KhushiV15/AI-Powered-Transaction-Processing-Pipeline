# AI-Powered Transaction Processing Pipeline

Upload a raw financial transaction CSV and get back cleaned data, flagged anomalies, and an AI-generated summary — processed entirely in the background.

The pipeline cleans messy CSVs, detects anomalies, classifies transactions using **Gemini 1.5 Flash**, and generates a narrative spend summary — all via a simple polling API.

---

## Tech Stack

| Layer | Technology |
|---|---|
| API Framework | FastAPI + Uvicorn |
| Database | PostgreSQL 16 |
| Job Queue | Celery + Redis 7 |
| LLM | Gemini 1.5 Flash (google-generativeai) |
| Containerisation | Docker + Docker Compose |

---

## Project Structure

```
├── app/
│   ├── main.py              # FastAPI entry point
│   ├── config.py            # Environment variable settings
│   ├── database.py          # PostgreSQL connection
│   ├── models.py            # DB tables: Job, Transaction, JobSummary
│   ├── schemas.py           # API request/response shapes
│   ├── celery_app.py        # Celery + Redis setup
│   ├── tasks.py             # Background job orchestrator
│   ├── routers/
│   │   └── jobs.py          # All 4 API endpoints
│   └── pipeline/
│       ├── cleaning.py      # Date normalisation, dedup, amount parsing
│       ├── anomaly.py       # Outlier + currency mismatch detection
│       └── llm.py           # Gemini API calls with retry + fallback
├── tests/
│   ├── test_cleaning.py     # Tests for cleaning pipeline stage
│   └── test_anomaly.py      # Tests for anomaly detection stage
├── data/
│   └── transactions.csv     # Sample CSV (use this to test)
├── docs/
│   ├── project_architecture.md
│   └── schema_design.md
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── .env.example
└── Makefile
```

---

## Setup & Installation

### Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed and running
- (Optional) A free Gemini API key from [https://aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey)

---

### Step 1 — Clone the repository

```bash
git clone https://github.com/your-username/transaction-pipeline.git
cd transaction-pipeline
```

---

### Step 2 — Configure environment

```bash
cp .env.example .env
```

Open `.env` and add your Gemini API key (optional — the pipeline works without it using a fallback classifier):

```env
DATABASE_URL=postgresql://postgres:postgres@db:5432/transactions_db
REDIS_URL=redis://redis:6379/0
GEMINI_API_KEY=your_key_here
LLM_BATCH_SIZE=20
UPLOAD_DIR=/data/uploads
```

---

### Step 3 — Start all services

```bash
docker compose up --build
```

This starts **4 services** in the correct order:
1. `db` — PostgreSQL (creates tables automatically)
2. `redis` — Redis message broker
3. `api` — FastAPI on port 8000
4. `worker` — Celery background worker

> First run takes ~2–3 minutes to pull images and install dependencies.

---

### Step 4 — Verify it's running

Open in browser: **http://localhost:8000/docs**

You should see the interactive Swagger UI. The API is ready.

---

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| POST | `/jobs/upload` | Upload CSV, returns `job_id` |
| GET | `/jobs/{job_id}/status` | Poll job status + summary |
| GET | `/jobs/{job_id}/results` | Full results when completed |
| GET | `/jobs` | List all jobs |
| GET | `/health` | Health check |

---

## Example curl Requests

### 1. Upload a CSV file

```bash
curl -X POST http://localhost:8000/jobs/upload \
  -F "file=@data/transactions.csv"
```

**Response:**
```json
{
  "job_id": "a1b2c3d4-1234-5678-abcd-ef1234567890",
  "status": "pending",
  "filename": "transactions.csv"
}
```

---

### 2. Check job status

Replace `<job_id>` with the UUID from step 1.

```bash
curl http://localhost:8000/jobs/a1b2c3d4-1234-5678-abcd-ef1234567890/status
```

**Response (pending):**
```json
{
  "job_id": "a1b2c3d4-...",
  "status": "pending",
  "filename": "transactions.csv",
  "created_at": "2024-09-04T10:00:00Z",
  "completed_at": null,
  "error_message": null,
  "summary": null
}
```

**Response (completed):**
```json
{
  "job_id": "a1b2c3d4-...",
  "status": "completed",
  "filename": "transactions.csv",
  "created_at": "2024-09-04T10:00:00Z",
  "completed_at": "2024-09-04T10:00:18Z",
  "error_message": null,
  "summary": {
    "row_count_raw": 97,
    "row_count_clean": 79,
    "anomaly_count": 12,
    "risk_level": "high",
    "spend_by_currency": {
      "INR": 654321.00,
      "USD": 89012.34
    },
    "category_breakdown": {
      "Food": 45678.90,
      "Shopping": 32100.50,
      "Travel": 28900.00,
      "Transport": 21300.00,
      "Utilities": 18700.00
    },
    "top_merchants": [
      {"merchant": "Jio Recharge", "total": 54321.00},
      {"merchant": "Flipkart", "total": 43210.00},
      {"merchant": "IRCTC", "total": 32100.00}
    ],
    "narrative": "Spending was concentrated in INR with 5 accounts showing normal activity. High-value outlier transactions were detected in accounts ACC002 and ACC005, suggesting potential fraud or data entry errors. Risk is elevated due to 12 flagged anomalies.",
    "llm_failed": false
  }
}
```

---

### 3. Get full results

```bash
curl http://localhost:8000/jobs/a1b2c3d4-1234-5678-abcd-ef1234567890/results
```

**Response:**
```json
{
  "job_id": "a1b2c3d4-...",
  "transactions": [
    {
      "id": "uuid-here",
      "txn_id": "TXN1065",
      "date": "2024-09-04",
      "merchant": "Flipkart",
      "amount": "10882.55",
      "currency": "INR",
      "status": "SUCCESS",
      "category": "Shopping",
      "account_id": "ACC003",
      "notes": "Refund expected",
      "is_anomaly": false,
      "anomaly_reason": null,
      "llm_category": null,
      "llm_failed": false
    }
  ],
  "anomalies": [
    {
      "id": "uuid-here",
      "txn_id": "TXN2000",
      "date": "2024-07-15",
      "merchant": "Jio Recharge",
      "amount": "175917.65",
      "currency": "INR",
      "status": "SUCCESS",
      "category": "Utilities",
      "account_id": "ACC002",
      "notes": null,
      "is_anomaly": true,
      "anomaly_reason": "amount exceeds 3x account median (9837.85)",
      "llm_category": "Utilities",
      "llm_failed": false
    }
  ],
  "category_breakdown": {
    "Food": 87654.30,
    "Shopping": 65432.10,
    "Travel": 43210.00,
    "Transport": 32100.00,
    "Utilities": 21000.00,
    "Uncategorised": 5400.00
  },
  "summary": {}
}
```

> Returns `HTTP 202` if the job is still pending or processing.

---

### 4. List all jobs

```bash
# All jobs
curl http://localhost:8000/jobs

# Filter by status
curl "http://localhost:8000/jobs?status=completed"
curl "http://localhost:8000/jobs?status=pending"
curl "http://localhost:8000/jobs?status=failed"
```

**Response:**
```json
[
  {
    "job_id": "a1b2c3d4-...",
    "filename": "transactions.csv",
    "status": "completed",
    "row_count_raw": 97,
    "row_count_clean": 79,
    "created_at": "2024-09-04T10:00:00Z",
    "completed_at": "2024-09-04T10:00:18Z"
  }
]
```

---

### 5. Health check

```bash
curl http://localhost:8000/health
```

**Response:**
```json
{"status": "ok"}
```

---

## End-to-End Test (copy-paste)

Run these commands in order in your terminal:

```bash
# 1. Upload the CSV
curl -X POST http://localhost:8000/jobs/upload \
  -F "file=@data/transactions.csv"

# 2. Copy the job_id from the response, then poll status
curl http://localhost:8000/jobs/<job_id>/status

# 3. Once status = "completed", get full results
curl http://localhost:8000/jobs/<job_id>/results
```

---

## Running Tests

Tests cover the cleaning and anomaly detection pipeline stages.

```bash
# From the project root (not inside Docker)
pip install -r requirements.txt
PYTHONPATH=. pytest tests/ -v
```

---

## LLM Behaviour

| Scenario | Result |
|---|---|
| `GEMINI_API_KEY` set + API healthy | Real Gemini 1.5 Flash classification + narrative |
| `GEMINI_API_KEY` not set | Deterministic keyword fallback, `llm_failed: true` on affected rows |
| API fails (retried 3×) | Exponential backoff (1s → 2s → 4s), fallback applied if all fail |

The pipeline **always completes**. LLM failure only affects category labels and narrative quality. It is surfaced transparently via `llm_failed` flags — the job never fails because of the LLM.

---

## Common Docker Commands

```bash
# Start all services (foreground)
docker compose up --build

# Start in background
docker compose up --build -d

# View live logs
docker compose logs -f

# View logs for one service
docker compose logs -f worker

# Stop all services
docker compose down

# Stop and wipe all data (fresh start)
docker compose down -v
```

---

## Architecture & Schema Docs

- [docs/project_architecture.md](docs/project_architecture.md) — System design, data flow diagram, tech-stack rationale, 100× scale analysis
- [docs/schema_design.md](docs/schema_design.md) — PostgreSQL schema with full rationale

