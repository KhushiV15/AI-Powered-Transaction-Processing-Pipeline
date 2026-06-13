import csv
import io
import os
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Job, JobStatus, JobSummary, Transaction
from app.schemas import (
    JobCreateResponse,
    JobListItem,
    JobResultsResponse,
    JobStatusResponse,
    JobSummaryOut,
    TransactionOut,
)
from app.tasks import process_job

router = APIRouter(prefix="/jobs", tags=["jobs"])

REQUIRED_COLUMNS = {
    "txn_id", "date", "merchant", "amount",
    "currency", "status", "category", "account_id", "notes",
}


def _build_summary_out(summary: JobSummary) -> JobSummaryOut:
    return JobSummaryOut(
        row_count_raw=summary.job.row_count_raw,
        row_count_clean=summary.job.row_count_clean,
        anomaly_count=summary.anomaly_count,
        risk_level=summary.risk_level,
        spend_by_currency=summary.spend_by_currency or {},
        category_breakdown=summary.category_breakdown or {},
        top_merchants=summary.top_merchants or [],
        narrative=summary.narrative,
        llm_failed=summary.llm_failed,
    )


@router.post("/upload", response_model=JobCreateResponse, status_code=202)
async def upload_csv(file: UploadFile = File(...), db: Session = Depends(get_db)):
    if not file.filename or not file.filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")

    content = await file.read()
    if not content.strip():
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    # Validate CSV headers
    try:
        text = content.decode("utf-8")
        reader = csv.DictReader(io.StringIO(text))
        headers = set(reader.fieldnames or [])
        missing = REQUIRED_COLUMNS - headers
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"CSV is missing required columns: {', '.join(sorted(missing))}",
            )
        rows = list(reader)
        if not rows:
            raise HTTPException(status_code=400, detail="CSV has no data rows.")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File is not valid UTF-8 CSV.")

    job_id = uuid.uuid4()
    raw_count = len(rows)

    # Save to shared volume
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    csv_path = os.path.join(settings.UPLOAD_DIR, f"{job_id}.csv")
    with open(csv_path, "wb") as f:
        f.write(content)

    # Create job record
    job = Job(
        id=job_id,
        filename=file.filename,
        status=JobStatus.pending,
        row_count_raw=raw_count,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    # Enqueue
    process_job.delay(str(job_id))

    return JobCreateResponse(job_id=job.id, status=job.status, filename=job.filename)


@router.get("/{job_id}/status", response_model=JobStatusResponse)
def get_job_status(job_id: uuid.UUID, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    summary_out = None
    if job.status == JobStatus.completed and job.summary:
        summary_out = _build_summary_out(job.summary)

    return JobStatusResponse(
        job_id=job.id,
        status=job.status,
        filename=job.filename,
        created_at=job.created_at,
        completed_at=job.completed_at,
        error_message=job.error_message,
        summary=summary_out,
    )


@router.get("/{job_id}/results", response_model=JobResultsResponse)
def get_job_results(job_id: uuid.UUID, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status == JobStatus.pending:
        raise HTTPException(status_code=202, detail="Job is still pending.")
    if job.status == JobStatus.processing:
        raise HTTPException(status_code=202, detail="Job is still processing.")
    if job.status == JobStatus.failed:
        raise HTTPException(status_code=422, detail=f"Job failed: {job.error_message}")

    transactions = db.query(Transaction).filter(Transaction.job_id == job_id).all()
    anomalies = [t for t in transactions if t.is_anomaly]

    summary = job.summary
    if not summary:
        raise HTTPException(status_code=500, detail="Summary not found for completed job.")

    return JobResultsResponse(
        job_id=job.id,
        transactions=[TransactionOut.model_validate(t) for t in transactions],
        anomalies=[TransactionOut.model_validate(t) for t in anomalies],
        category_breakdown=summary.category_breakdown or {},
        summary=_build_summary_out(summary),
    )


@router.get("", response_model=List[JobListItem])
def list_jobs(
    status: Optional[JobStatus] = Query(None),
    db: Session = Depends(get_db),
):
    query = db.query(Job)
    if status:
        query = query.filter(Job.status == status)
    jobs = query.order_by(Job.created_at.desc()).all()
    return [
        JobListItem(
            job_id=j.id,
            filename=j.filename,
            status=j.status,
            row_count_raw=j.row_count_raw,
            row_count_clean=j.row_count_clean,
            created_at=j.created_at,
            completed_at=j.completed_at,
        )
        for j in jobs
    ]
