import hashlib
import json

from auth import database_dependency, user_dependency
from config import get_settings
from delivery import publish_after_commit
from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from limits import ACTIVE, capacity, connection, serialize_admission
from models import (
    Attempt,
    File,
    Job,
    JobHistory,
    JobStatus,
    Priority,
    ProcessingResult,
    User,
    utc_now,
)
from schemas import JobCreate, JobOut, ResultOut
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from storage import storage

from routers.files import owned

settings = get_settings()
router = APIRouter()

redis_client = connection()

IMAGE_OPERATIONS = {"resize", "compress", "thumbnail"}
PDF_OPERATIONS = {"extract_text", "generate_preview"}


def validate_operations_for_file(file: File, operations: list[str]):
    if not operations:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one processing operation must be specified",
        )

    ext = (file.extension or "").lower()
    if ext in {".jpg", ".jpeg", ".png", ".webp"}:
        allowed = IMAGE_OPERATIONS
        file_kind = "image"
    elif ext == ".pdf":
        allowed = PDF_OPERATIONS
        file_kind = "PDF"
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{ext}'",
        )

    invalid_ops = [op for op in operations if op not in allowed]
    if invalid_ops:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid operations for {file_kind}: {invalid_ops}. Allowed: {list(allowed)}",
        )


@router.post("/", response_model=JobOut, status_code=status.HTTP_201_CREATED)
async def create_job(
    job_data: JobCreate,
    request: Request,
    request_key: str | None = Header(
        None, alias="Idempotency-Key", pattern=r"^[a-zA-Z0-9_.:-]{1,128}$"
    ),
    current_user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    job_data.priority = job_data.priority.upper()
    canonical = job_data.model_dump()
    canonical["operations"] = sorted(job_data.operations)
    fingerprint = hashlib.sha256(
        json.dumps(canonical, sort_keys=True).encode()
    ).hexdigest()
    await serialize_admission(db)
    query = select(Job).where(Job.user_id == current_user.id)
    if request_key:
        query = query.where(Job.request_key == request_key)
    else:
        query = query.where(
            Job.request_key.is_(None),
            Job.fingerprint == fingerprint,
            Job.status.in_(ACTIVE),
        )
    previous = await db.scalar(query.order_by(Job.id.desc()))
    if previous:
        if previous.fingerprint != fingerprint:
            raise HTTPException(
                409, "Idempotency key already used with different input"
            )
        request.state.job = previous.id
        return previous
    # Verify file ownership and existence
    result = await db.execute(
        select(File)
        .where(
            File.id == job_data.file_id,
            File.user_id == current_user.id,
            File.deleted.is_(False),
        )
        .with_for_update()
    )
    file = result.scalar_one_or_none()
    if not file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="File not found"
        )

    # Validate priority
    priority_upper = job_data.priority.upper()
    if priority_upper not in [p.value for p in Priority]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid priority '{job_data.priority}'. Allowed: {[p.value for p in Priority]}",
        )

    # Validate operations for file type
    validate_operations_for_file(file, job_data.operations)

    await capacity(db, current_user.id)
    job = Job(
        fingerprint=fingerprint,
        request_key=request_key,
        user_id=current_user.id,
        file_id=job_data.file_id,
        operations=job_data.operations,
        parameters=job_data.parameters.model_dump(),
        priority=priority_upper,
        status=JobStatus.QUEUED.value,
        retry_count=0,
        max_retries=settings.max_attempts,
    )
    db.add(job)
    await db.commit()

    request.state.job = job.id
    # Enqueue in Redis with priority aging score
    await publish_after_commit(redis_client, job.id)

    return job


@router.get("/", response_model=list[JobOut])
async def list_jobs(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    state: JobStatus | None = None,
    current_user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    result = await db.execute(
        select(Job)
        .where(
            Job.user_id == current_user.id, Job.status == state.value if state else True
        )
        .order_by(Job.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all()


@router.get("/{job_id}", response_model=JobOut)
async def get_job(
    job_id: int,
    current_user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    result = await db.execute(
        select(Job).where(Job.id == job_id, Job.user_id == current_user.id)
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Job not found"
        )
    return job


@router.get("/{job_id}/results", response_model=list[ResultOut])
async def get_job_results(
    job_id: int,
    current_user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    result = await db.execute(
        select(Job).where(Job.id == job_id, Job.user_id == current_user.id)
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Job not found"
        )

    res_result = await db.execute(
        select(ProcessingResult).where(ProcessingResult.job_id == job_id)
    )
    results = res_result.scalars().all()

    # Attach presigned download URLs
    for r in results:
        r.download_url = storage.get_presigned_url(r.storage_key, expires=3600)

    return results


@router.get("/{job_id}/attempts")
async def attempts(
    job_id: int,
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    await get_job(job_id, user, db)
    return (
        (
            await db.execute(
                select(
                    Attempt.id,
                    Attempt.started_at,
                    Attempt.finished_at,
                    Attempt.outcome,
                    Attempt.reason,
                    Attempt.delay,
                )
                .where(Attempt.job_id == job_id)
                .order_by(Attempt.started_at)
            )
        )
        .mappings()
        .all()
    )


@router.get("/{job_id}/history")
async def history(
    job_id: int,
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    await get_job(job_id, user, db)
    return (
        await db.scalars(
            select(JobHistory)
            .where(JobHistory.job_id == job_id)
            .order_by(JobHistory.id)
        )
    ).all()


async def lock_job(job_id, user, db, expected):
    job = await db.scalar(
        select(Job).where(Job.id == job_id, Job.user_id == user.id).with_for_update()
    )
    if not job:
        raise HTTPException(404, "Job not found")
    if job.status != expected:
        raise HTTPException(400, f"Expected {expected} job")
    return job


@router.post("/{job_id}/retry", response_model=JobOut)
async def retry_job(
    job_id: int,
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    await serialize_admission(db)
    job = await lock_job(job_id, user, db, "FAILED")
    if job.error_message == "INPUT_NOT_FOUND":
        raise HTTPException(
            409, "Original input missing. Upload a new file and create a new job."
        )
    await capacity(db, user.id)
    await owned(job.file_id, user, db, True)
    job.status = "QUEUED"
    job.retry_count = 0
    job.progress = 0
    job.error_message = job.started_at = job.completed_at = None
    await db.commit()
    await publish_after_commit(redis_client, job.id)
    return job


@router.post("/{job_id}/cancel", response_model=JobOut)
async def cancel_job(
    job_id: int,
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    job = await lock_job(job_id, user, db, "QUEUED")
    job.status = "CANCELLED"
    job.completed_at = utc_now()
    await db.commit()
    await publish_after_commit(redis_client, job.id)
    return job
