from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from uuid import UUID
from pydantic import BaseModel
from app.models import JobStatus


class JobCreateResponse(BaseModel):
    job_id: UUID
    status: JobStatus
    filename: str


class JobSummaryOut(BaseModel):
    row_count_raw: Optional[int]
    row_count_clean: Optional[int]
    anomaly_count: int
    risk_level: Optional[str]
    spend_by_currency: Dict[str, Any]
    category_breakdown: Dict[str, Any]
    top_merchants: List[Any]
    narrative: Optional[str]
    llm_failed: bool


class JobStatusResponse(BaseModel):
    job_id: UUID
    status: JobStatus
    filename: str
    created_at: datetime
    completed_at: Optional[datetime]
    error_message: Optional[str]
    summary: Optional[JobSummaryOut] = None

    model_config = {"from_attributes": True}


class TransactionOut(BaseModel):
    id: UUID
    txn_id: Optional[str]
    date: Optional[date]
    merchant: str
    amount: Decimal
    currency: str
    status: str
    category: str
    account_id: str
    notes: Optional[str]
    is_anomaly: bool
    anomaly_reason: Optional[str]
    llm_category: Optional[str]
    llm_failed: bool

    model_config = {"from_attributes": True}


class JobResultsResponse(BaseModel):
    job_id: UUID
    transactions: List[TransactionOut]
    anomalies: List[TransactionOut]
    category_breakdown: Dict[str, Any]
    summary: JobSummaryOut


class JobListItem(BaseModel):
    job_id: UUID
    filename: str
    status: JobStatus
    row_count_raw: Optional[int]
    row_count_clean: Optional[int]
    created_at: datetime
    completed_at: Optional[datetime]

    model_config = {"from_attributes": True}
