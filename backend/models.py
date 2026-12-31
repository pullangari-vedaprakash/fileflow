from datetime import UTC, datetime
from enum import StrEnum

from database import Base
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import relationship


def utc_now():
    return datetime.now(UTC).replace(tzinfo=None)


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    RETRY_WAIT = "RETRY_WAIT"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class Priority(StrEnum):
    HIGH = "HIGH"
    NORMAL = "NORMAL"
    LOW = "LOW"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    files = relationship("File", back_populates="user", cascade="all, delete-orphan")
    jobs = relationship("Job", back_populates="user", cascade="all, delete-orphan")


class File(Base):
    __tablename__ = "files"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    original_name = Column(String(512), nullable=False)
    storage_key = Column(String(1024), nullable=False, unique=True)
    mime_type = Column(String(128))
    extension = Column(String(16))
    checksum = Column(String(64))
    size = Column(Integer)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)
    deleted = Column(Boolean, default=False, nullable=False)

    user = relationship("User", back_populates="files")
    jobs = relationship("Job", back_populates="file", cascade="all, delete-orphan")

    __table_args__ = (Index("ix_files_user_created", "user_id", "created_at"),)


class Job(Base):
    __tablename__ = "jobs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    file_id = Column(
        Integer, ForeignKey("files.id", ondelete="CASCADE"), nullable=False, index=True
    )
    request_key = Column(String(128))
    fingerprint = Column(String(64))
    attempt_id = Column(String(32))
    lease_until = Column(DateTime, index=True)
    retry_at = Column(DateTime, index=True)
    parameters = Column(JSON, nullable=False, server_default="{}")
    operations = Column(JSON, nullable=False)  # list of operation names
    priority = Column(
        String(16), default=Priority.NORMAL.value, nullable=False, index=True
    )
    status = Column(
        String(32), default=JobStatus.QUEUED.value, nullable=False, index=True
    )
    progress = Column(Float, default=0.0, nullable=False)
    retry_count = Column(Integer, default=0, nullable=False)
    max_retries = Column(Integer, default=3, nullable=False)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    user = relationship("User", back_populates="jobs")
    file = relationship("File", back_populates="jobs")
    results = relationship(
        "ProcessingResult", back_populates="job", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("uq_user_request", "user_id", "request_key", unique=True),
        Index("ix_active_fingerprint", "user_id", "fingerprint", "status"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
        CheckConstraint("priority IN ('LOW','NORMAL','HIGH')", name="valid_priority"),
        CheckConstraint(
            "status IN ('QUEUED','PROCESSING','RETRY_WAIT','COMPLETED','FAILED','CANCELLED')",
            name="valid_status",
        ),
        Index("ix_jobs_user_created", "user_id", "created_at"),
        Index("ix_jobs_status_created", "status", "created_at"),
        Index("ix_jobs_priority_created", "priority", "created_at"),
    )


class ProcessingResult(Base):
    __tablename__ = "results"
    attempt_id = Column(String(32))
    __table_args__ = (
        Index(
            "uq_job_output",
            "job_id",
            "type",
            unique=True,
            postgresql_where=text("attempt_id IS NOT NULL"),
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(
        Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type = Column(
        String(64), nullable=False
    )  # e.g. "resized", "thumbnail", "text", "preview"
    storage_key = Column(String(1024), nullable=False)
    file_name = Column(String(512))
    result_metadata = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    job = relationship("Job", back_populates="results")


class Worker(Base):
    __tablename__ = "workers"

    id = Column(String(64), primary_key=True)
    status = Column(String(32), default="IDLE", nullable=False)
    current_job_id = Column(Integer, nullable=True)
    last_heartbeat = Column(DateTime, default=utc_now, nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    __table_args__ = (Index("ix_workers_heartbeat_status", "last_heartbeat", "status"),)


class Session(Base):
    __tablename__ = "sessions"
    id = Column(String(64), primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    expires = Column(DateTime, nullable=False, index=True)


class JobHistory(Base):
    __tablename__ = "job_history"
    id = Column(Integer, primary_key=True)
    job_id = Column(
        Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status = Column(String(32), nullable=False)
    reason = Column(Text)
    recorded_at = Column(DateTime, nullable=False)


class Attempt(Base):
    __tablename__ = "attempts"
    id = Column(String(32), primary_key=True)
    job_id = Column(
        Integer, ForeignKey("jobs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    worker_id = Column(String(64), nullable=False)
    started_at = Column(DateTime, nullable=False)
    finished_at = Column(DateTime)
    outcome = Column(String(32), nullable=False, default="RUNNING")
    reason = Column(String(256))
    delay = Column(Float)
    cleaned = Column(Boolean, nullable=False, server_default="false")
    __table_args__ = (
        Index(
            "uq_active_attempt",
            "job_id",
            unique=True,
            postgresql_where=text("finished_at IS NULL"),
        ),
    )


class Outbox(Base):
    __tablename__ = "outbox"
    id = Column(Integer, primary_key=True)
    job_id = Column(
        Integer, ForeignKey("jobs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    state = Column(String(16), nullable=False, default="PENDING")
    failures = Column(Integer, nullable=False, default=0)
    available_at = Column(DateTime, nullable=False, default=utc_now)
    published_at = Column(DateTime)
    __table_args__ = (Index("ix_dispatch", "state", "available_at"),)


class Garbage(Base):
    __tablename__ = "garbage"
    key = Column(String(1024), primary_key=True)
    due = Column(DateTime, index=True, nullable=False)
