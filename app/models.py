import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    Column, String, Integer, Boolean, Text, Numeric,
    Date, ForeignKey, DateTime, Enum as SAEnum
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from app.database import Base
import enum


class JobStatus(str, enum.Enum):
    pending = "pending"
    processing = "processing"
    completed = "completed"
    failed = "failed"


class Job(Base):
    __tablename__ = "jobs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    filename = Column(String, nullable=False)
    status = Column(SAEnum(JobStatus), nullable=False, default=JobStatus.pending, index=True)
    row_count_raw = Column(Integer)
    row_count_clean = Column(Integer)
    error_message = Column(Text)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at = Column(DateTime(timezone=True))

    transactions = relationship("Transaction", back_populates="job", cascade="all, delete-orphan")
    summary = relationship("JobSummary", back_populates="job", uselist=False, cascade="all, delete-orphan")


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)

    txn_id = Column(String)
    date = Column(Date)
    merchant = Column(String, nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    currency = Column(String(3), nullable=False)
    status = Column(String, nullable=False)
    category = Column(String, nullable=False)
    account_id = Column(String, nullable=False)
    notes = Column(Text)

    is_anomaly = Column(Boolean, nullable=False, default=False, index=True)
    anomaly_reason = Column(Text)

    llm_category = Column(String)
    llm_raw_response = Column(Text)
    llm_failed = Column(Boolean, nullable=False, default=False)

    job = relationship("Job", back_populates="transactions")


class JobSummary(Base):
    __tablename__ = "job_summaries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, unique=True)

    total_spend_inr = Column(Numeric(16, 2), nullable=False, default=0)
    total_spend_usd = Column(Numeric(16, 2), nullable=False, default=0)
    spend_by_currency = Column(JSONB, nullable=False, default=dict)
    top_merchants = Column(JSONB, nullable=False, default=list)
    category_breakdown = Column(JSONB, nullable=False, default=dict)
    anomaly_count = Column(Integer, nullable=False, default=0)
    narrative = Column(Text)
    risk_level = Column(String)
    llm_failed = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    job = relationship("Job", back_populates="summary")
