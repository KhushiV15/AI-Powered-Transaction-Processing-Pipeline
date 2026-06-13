# Database Schema Design

PostgreSQL 16. Tables created automatically via `Base.metadata.create_all()` at API startup.

---

## Entity-Relationship Overview

```
jobs (1) ──────< transactions (many)
jobs (1) ──────── job_summaries (1)
```

---

## Table: `jobs`

Tracks the lifecycle of a single CSV upload and its processing state.

```sql
CREATE TYPE job_status AS ENUM ('pending', 'processing', 'completed', 'failed');

CREATE TABLE jobs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    filename        TEXT NOT NULL,
    status          job_status NOT NULL DEFAULT 'pending',
    row_count_raw   INTEGER,                -- rows in original CSV (pre-dedup)
    row_count_clean INTEGER,                -- rows after cleaning and dedup
    error_message   TEXT,                   -- populated only on status=failed
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at    TIMESTAMPTZ             -- set when status transitions to completed/failed
);

CREATE INDEX idx_jobs_status ON jobs (status);
```

**Rationale:**
- `UUID` primary key avoids sequential ID enumeration (a minor security hygiene point).
- `job_status` as a native Postgres enum gives a DB-level constraint and clean `?status=` filtering.
- `row_count_raw` vs `row_count_clean` lets the caller see exactly how many rows were dropped by deduplication.
- `error_message` is `NULL` for successful jobs and populated only when an unrecoverable non-LLM error occurs (e.g., unparseable CSV).

---

## Table: `transactions`

One row per cleaned transaction. Stores both the cleaned values and the enrichment metadata (anomaly flags, LLM outputs).

```sql
CREATE TABLE transactions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id              UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,

    -- cleaned fields
    txn_id              TEXT,                   -- NULL if blank in source
    date                DATE,                   -- NULL if all parse formats fail
    merchant            TEXT NOT NULL,
    amount              NUMERIC(14, 2) NOT NULL,
    currency            CHAR(3) NOT NULL,       -- always uppercased: INR / USD
    status              TEXT NOT NULL,          -- always uppercased: SUCCESS / FAILED / PENDING
    category            TEXT NOT NULL,          -- 'Uncategorised' if originally blank
    account_id          TEXT NOT NULL,
    notes               TEXT,

    -- anomaly detection
    is_anomaly          BOOLEAN NOT NULL DEFAULT FALSE,
    anomaly_reason      TEXT,                   -- e.g. "3x median outlier; USD with domestic merchant"

    -- LLM enrichment
    llm_category        TEXT,                   -- assigned category (may differ from cleaned category)
    llm_raw_response    TEXT,                   -- raw JSON from Gemini for debugging
    llm_failed          BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX idx_transactions_job_id ON transactions (job_id);
CREATE INDEX idx_transactions_is_anomaly ON transactions (job_id, is_anomaly);
```

**Rationale:**
- `ON DELETE CASCADE` lets the whole job be removed cleanly in a future admin operation.
- `NUMERIC(14, 2)` is exact (no floating-point rounding) — critical for financial amounts.
- `CHAR(3)` for currency enforces the 3-letter code length at the DB layer.
- `llm_category` is separate from `category` so the original cleaned value is always preserved; the consumer can choose which to display.
- `llm_failed` allows the API to surface which rows had LLM fallback applied, keeping the behaviour transparent without failing the entire job.
- The composite index `(job_id, is_anomaly)` optimises the common query pattern of fetching only anomalous transactions for a specific job.

---

## Table: `job_summaries`

One-to-one with `jobs`. Stores the aggregated statistics and LLM narrative produced after the pipeline completes.

```sql
CREATE TABLE job_summaries (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id              UUID NOT NULL UNIQUE REFERENCES jobs(id) ON DELETE CASCADE,

    -- computed aggregates
    total_spend_inr     NUMERIC(16, 2) NOT NULL DEFAULT 0,
    total_spend_usd     NUMERIC(16, 2) NOT NULL DEFAULT 0,
    spend_by_currency   JSONB NOT NULL DEFAULT '{}',
    -- e.g. {"INR": 123456.78, "USD": 1234.56}

    top_merchants       JSONB NOT NULL DEFAULT '[]',
    -- e.g. [{"merchant": "Jio Recharge", "total": 54321.0, "count": 5}, ...]

    category_breakdown  JSONB NOT NULL DEFAULT '{}',
    -- e.g. {"Food": 23456.78, "Shopping": 12345.0, ...}

    anomaly_count       INTEGER NOT NULL DEFAULT 0,
    narrative           TEXT,                   -- 2-3 sentence LLM-generated summary
    risk_level          TEXT,                   -- "low" | "medium" | "high"
    llm_failed          BOOLEAN NOT NULL DEFAULT FALSE,  -- true if narrative is from fallback template

    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

**Rationale:**
- `UNIQUE` on `job_id` enforces the one-to-one relationship at the DB layer (prevents double-inserts on task retry).
- `JSONB` for `spend_by_currency`, `top_merchants`, and `category_breakdown` avoids separate lookup tables for these ad-hoc aggregates while still being queryable with Postgres JSON operators if needed.
- Scalar `total_spend_inr` / `total_spend_usd` are denormalised from `spend_by_currency` for convenient status-endpoint responses without parsing JSON.
- `llm_failed` at the summary level (separate from the per-row flag) lets the status endpoint surface "narrative was computed without LLM" cleanly.

---

## Design Decisions

### Why not one normalised table for categories / currencies?
The dataset has a fixed, small set of valid currencies (INR, USD) and categories. Normalising them into lookup tables adds join complexity for no query benefit at this scale.

### Why UUIDs instead of serial integers?
Serial integers are predictable and trivially enumerable (`/jobs/1`, `/jobs/2`). UUIDs make job IDs opaque, preventing accidental information disclosure in a public API.

### Production upgrade path
Replace `Base.metadata.create_all()` with Alembic migrations (`alembic init`, `alembic revision --autogenerate`) before any shared-environment deploy. The current approach is intentional for zero-setup local demo.
