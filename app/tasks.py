import logging
import os
from datetime import datetime, timezone
from uuid import UUID

import pandas as pd

from app.celery_app import celery
from app.config import settings
from app.database import SessionLocal
from app.models import Job, JobStatus, JobSummary, Transaction
from app.pipeline import cleaning, anomaly, llm

logger = logging.getLogger(__name__)


@celery.task(name="app.tasks.process_job", bind=True, max_retries=0)
def process_job(self, job_id: str):
    db = SessionLocal()
    try:
        job = db.get(Job, UUID(job_id))
        if not job:
            logger.error("Job %s not found", job_id)
            return

        job.status = JobStatus.processing
        db.commit()

        # Read uploaded CSV
        csv_path = os.path.join(settings.UPLOAD_DIR, f"{job_id}.csv")
        df = pd.read_csv(csv_path, dtype=str)

        # Stage 1: Cleaning
        df, raw_count = cleaning.clean(df)
        clean_count = len(df)

        # Stage 2: Anomaly Detection
        df = anomaly.detect(df)

        # Stage 3: LLM Classification
        df = llm.classify_uncategorised(df)

        # Stage 4: LLM Narrative Summary
        anomaly_count = int(df["is_anomaly"].sum())
        summary_data = llm.generate_narrative(df, anomaly_count)

        # Persist transactions
        for _, row in df.iterrows():
            txn = Transaction(
                job_id=job.id,
                txn_id=row.get("txn_id") or None,
                date=row.get("date") if pd.notna(row.get("date")) else None,
                merchant=str(row["merchant"]),
                amount=float(row["amount"]),
                currency=str(row["currency"]),
                status=str(row["status"]),
                category=str(row["category"]),
                account_id=str(row["account_id"]),
                notes=row.get("notes") or None,
                is_anomaly=bool(row["is_anomaly"]),
                anomaly_reason=row.get("anomaly_reason") or None,
                llm_category=row.get("llm_category") or None,
                llm_raw_response=row.get("llm_raw_response") or None,
                llm_failed=bool(row.get("llm_failed", False)),
            )
            db.add(txn)

        # Compute per-category breakdown
        category_breakdown = (
            df.groupby("category")["amount"].sum().apply(float).to_dict()
        )

        # Persist summary
        spend_by_currency = summary_data.get("spend_by_currency", {})
        job_summary = JobSummary(
            job_id=job.id,
            total_spend_inr=float(spend_by_currency.get("INR", 0)),
            total_spend_usd=float(spend_by_currency.get("USD", 0)),
            spend_by_currency=spend_by_currency,
            top_merchants=summary_data.get("top_3_merchants", []),
            category_breakdown=category_breakdown,
            anomaly_count=anomaly_count,
            narrative=summary_data.get("narrative"),
            risk_level=summary_data.get("risk_level"),
            llm_failed=bool(summary_data.get("llm_failed", False)),
        )
        db.add(job_summary)

        # Finalise job
        job.row_count_raw = raw_count
        job.row_count_clean = clean_count
        job.status = JobStatus.completed
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        logger.info("Job %s completed: %d/%d rows", job_id, clean_count, raw_count)

    except Exception as exc:
        logger.exception("Job %s failed: %s", job_id, exc)
        try:
            job = db.get(Job, UUID(job_id))
            if job:
                job.status = JobStatus.failed
                job.error_message = str(exc)
                job.completed_at = datetime.now(timezone.utc)
                db.commit()
        except Exception:
            pass
    finally:
        db.close()
