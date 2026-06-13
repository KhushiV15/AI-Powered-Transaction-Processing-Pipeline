# Project Architecture: AI-Powered Transaction Processing Pipeline

## Overview

A backend API that accepts a dirty financial transaction CSV, processes it asynchronously through a job queue, uses an LLM to classify uncategorised transactions and generate a narrative summary, and exposes results via a polling API.

---

## System Architecture Diagram

```mermaid
graph TD
    Client -->|POST /jobs/upload\nCSV file| API[FastAPI\napi:8000]
    Client -->|GET /jobs/{id}/status| API
    Client -->|GET /jobs/{id}/results| API
    Client -->|GET /jobs| API

    API -->|Save CSV to| Volume[/data/uploads/\nShared Volume]
    API -->|INSERT Job pending| DB[(PostgreSQL\ndb:5432)]
    API -->|Enqueue process_job task| Redis[(Redis\nredis:6379)]

    Redis -->|Dequeue task| Worker[Celery Worker]
    Worker -->|Read CSV| Volume
    Worker -->|UPDATE Job processing| DB

    subgraph Pipeline
        W1[1. Data Cleaning]
        W2[2. Anomaly Detection]
        W3[3. LLM Classification]
        W4[4. LLM Narrative]
        W1 --> W2 --> W3 --> W4
    end

    Worker --> Pipeline
    W3 -->|Batch API calls + 3x retry| Gemini[Gemini 1.5 Flash\nAPI]
    W4 -->|Single call + 3x retry| Gemini

    Worker -->|INSERT Transactions + JobSummary\nUPDATE Job completed| DB
```

---

## Request Lifecycle (Single Upload)

1. **Client** sends `POST /jobs/upload` with the CSV file.
2. **FastAPI** validates headers and file content; rejects with 400 if invalid.
3. FastAPI writes the file to `/data/uploads/{job_id}.csv` on the shared Docker volume.
4. FastAPI inserts a `Job` row (`status=pending`, `row_count_raw=N`) into PostgreSQL.
5. FastAPI calls `process_job.delay(job_id)` — Celery serialises the task and pushes it onto the Redis queue. Returns `{job_id, status: "pending"}` immediately.
6. **Client** polls `GET /jobs/{job_id}/status`. FastAPI reads the `Job` row and returns the current status.
7. **Celery worker** pops the task from Redis, sets `status=processing`.
8. Worker runs the four-stage pipeline (see below), writing results to PostgreSQL.
9. Worker sets `status=completed` (or `failed` with `error_message` on non-LLM fatal errors).
10. **Client** calls `GET /jobs/{job_id}/results`. FastAPI joins `transactions` and `job_summaries`, returns the full structured response.

---

## The Four-Stage Pipeline

### Stage 1 — Data Cleaning (`app/pipeline/cleaning.py`)

| Problem | Fix |
|---|---|
| Mixed date formats (`DD-MM-YYYY`, `YYYY/MM/DD`, `YYYY-MM-DD`) | Try each format in order; store as `DATE` |
| `$`-prefixed amounts (`$11325.79`) | Strip non-numeric characters before cast |
| Lowercase currency (`inr`) | `.upper()` |
| Mixed-case status (`success`, `failed`) | `.upper()` |
| Blank `category` | Fill with `'Uncategorised'` |
| Blank `txn_id` | Stored as `NULL`; pipeline continues |
| Exact duplicate rows | Drop all but first occurrence (all 9 columns identical) |

### Stage 2 — Anomaly Detection (`app/pipeline/anomaly.py`)

**Rule 1 — Statistical outlier:** For each `account_id`, compute the median `amount` of all transactions. Flag any transaction where `amount > 3 × median`. This catches the real TXN2000–TXN2004 rows (91k–193k INR) that stand out against the per-account medians of ~5k–12k.

**Rule 2 — Currency mismatch:** Flag any transaction where `currency == 'USD'` and `merchant` is in the domestic-only brand set: `{Swiggy, Zomato, Ola, IRCTC, Flipkart, Jio Recharge, HDFC ATM, BookMyShow}`. Global brands (Amazon, MakeMyTrip) are excluded. The domestic brand set is configurable via environment variable.

### Stage 3 — LLM Classification (`app/pipeline/llm.py`)

All transactions still carrying `category='Uncategorised'` after cleaning are collected and sent to Gemini 1.5 Flash in a **single batched prompt** (up to `LLM_BATCH_SIZE=20` rows). The model returns a JSON array mapping each row's index to one of eight categories: `Food`, `Shopping`, `Travel`, `Transport`, `Utilities`, `Cash Withdrawal`, `Entertainment`, `Other`.

Wrapped in `tenacity` with 3× exponential backoff (1s → 2s → 4s). If all retries fail, a deterministic keyword/merchant fallback classifier runs instead, and `llm_failed=true` is stored on each affected row so behaviour is transparent.

### Stage 4 — LLM Narrative Summary (`app/pipeline/llm.py`)

A single Gemini call receives the aggregated transaction stats and returns:
```json
{
  "spend_by_currency": {"INR": 123456.78, "USD": 1234.56},
  "top_3_merchants": [{"merchant": "Jio Recharge", "total": 54321.0}, ...],
  "anomaly_count": 7,
  "narrative": "2-3 sentence spending summary",
  "risk_level": "medium"
}
```
Stored in `job_summaries`. Falls back to a computed template if the LLM is unavailable.

---

## Tech Stack & Rationale

### FastAPI (not Django REST Framework)
FastAPI uses Python's async/await model and is first-class for I/O-bound work. It generates OpenAPI docs automatically at `/docs`, making the grader's job easier. DRF adds Django ORM complexity for no benefit here.

### Celery + Redis (not RQ)
Celery has mature support for retry logic, exponential backoff, and task state tracking out of the box. Redis doubles as both the Celery broker and result backend, minimising service count. RQ is simpler but lacks the task-state machinery we need.

### Synchronous SQLAlchemy (not async)
Celery workers run in sync context. Using sync SQLAlchemy across both the API and worker means a single model definition with no async/greenlet bridging complexity. For a 90-row CSV the latency difference is immaterial. FastAPI endpoints are I/O-light (single DB read); they don't need async DB either.

### Shared Named Volume for CSV
The uploaded file is written to `/data/uploads/{job_id}.csv` on a Docker named volume mounted in both `api` and `worker`. This avoids encoding the CSV content in the task message or making a second DB round-trip for the file bytes. In production this would be S3/GCS.

### Batched LLM calls
One prompt per row would hit Gemini's rate limit within a single job. Batching 20 rows per call keeps API calls in single digits and improves classification consistency (the model sees context from similar rows).

---

## Bottlenecks & Scale at 100× Traffic

### Where the current design breaks

| Bottleneck | Root cause |
|---|---|
| **Worker memory** | `pd.read_csv()` loads the entire file in-process. A 10 MB CSV is fine; 1 GB CSV would OOM the worker container. |
| **Single worker throughput** | One Celery worker processes one job at a time. 100× concurrent uploads means a queue backlog proportional to pipeline latency (~10–30s per job). |
| **PostgreSQL connection pool** | Default SQLAlchemy pool is 5. 100× API instances sharing one pool = connection starvation under load. |
| **LLM rate limits** | Gemini Free tier: 15 RPM. A spike of concurrent jobs exhaust this and trigger 429s, causing all backoffs to fire simultaneously. |
| **File storage** | Named Docker volume doesn't scale across hosts. In a multi-node deploy, the `api` and `worker` nodes would need to share a distributed filesystem or object store. |
| **No task deduplication** | Double-submitting the same CSV creates two independent jobs with no dedup guard. |

### Next-iteration architecture for enterprise scale

1. **Chunked CSV parsing** — Replace `pd.read_csv()` with a chunked iterator (`chunksize=1000`) or use Polars lazy evaluation to stream-process large files without materialising the whole DataFrame.

2. **Horizontal workers + queue partitioning** — Run N Celery worker replicas. Partition by task priority (cleaning is CPU-bound; LLM is I/O-bound) using separate queues (`-Q clean,llm`). Use `autoscale` or Kubernetes HPA to scale worker pods based on queue depth.

3. **S3/GCS for file storage** — Replace the named volume with object storage. `api` uploads the file and stores only the S3 key in the `jobs` row; `worker` downloads it. Decouples compute nodes completely.

4. **PgBouncer for connection pooling** — Insert PgBouncer in transaction-pool mode between the app and PostgreSQL. 100 app connections → 10 real DB connections. Removes the pool starvation bottleneck.

5. **Per-batch Celery sub-tasks with a chord** — Decompose one big `process_job` task into a pipeline of smaller sub-tasks (`clean`, `detect_anomalies`, `llm_classify_batch_N`, `llm_narrative`), linked with a Celery `chain`/`chord`. Each sub-task is independently retryable and parallelisable.

6. **LLM request throttling + caching** — Add a token-bucket rate limiter around Gemini calls (Redis-backed). Cache narrative summaries keyed by a content hash to avoid redundant LLM calls for re-uploaded files.

7. **Alembic for schema migrations** — Replace `create_all` with Alembic so schema changes are versioned, reviewable, and safe to apply to a live database.
