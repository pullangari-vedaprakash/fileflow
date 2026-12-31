"""PostgreSQL is the only authority for execution ownership."""

import random
from datetime import timedelta
from uuid import uuid4

from config import get_settings
from database import async_session
from delivery import clock
from models import Attempt, Job
from sqlalchemy import select, update

settings = get_settings()


class LostLease(Exception):
    pass


def retry_delay(number, rng=random.uniform):
    window = min(settings.retry_cap, settings.retry_base * 2 ** min(number - 1, 20))
    return rng(window / 2, window)


async def claim(job_id, worker_id):
    token = uuid4().hex
    async with async_session.begin() as db:
        job = await db.scalar(
            update(Job)
            .where(Job.id == job_id, Job.status == "QUEUED")
            .values(
                status="PROCESSING",
                attempt_id=token,
                lease_until=clock + timedelta(seconds=settings.lease_seconds),
                started_at=clock,
                error_message=None,
                progress=0,
            )
            .returning(Job)
        )
        if job:
            db.add(
                Attempt(
                    id=token,
                    worker_id=worker_id,
                    job_id=job_id,
                    started_at=job.started_at,
                )
            )
        return job


def fence(jid, token):
    return (
        Job.id == jid,
        Job.status == "PROCESSING",
        Job.attempt_id == token,
        Job.lease_until > clock,
    )


async def progress(jid, token, value):
    async with async_session.begin() as db:
        updated = await db.scalar(
            update(Job)
            .where(*fence(jid, token))
            .values(progress=value)
            .returning(Job.id)
        )
        if updated is None:
            raise LostLease


async def renew(tokens):
    if not tokens:
        return
    async with async_session.begin() as db:
        await db.execute(
            update(Job)
            .where(
                Job.status == "PROCESSING",
                Job.attempt_id.in_(tokens),
                Job.lease_until > clock,
            )
            .values(lease_until=clock + timedelta(seconds=settings.lease_seconds))
        )


def fail(job, attempt, now, reason, permanent=False):
    attempt.finished_at = now
    attempt.reason = reason
    job.error_message = reason
    job.retry_count += 1
    job.lease_until = None
    job.attempt_id = None
    if permanent or job.retry_count >= job.max_retries:
        attempt.outcome = "PERMANENT" if permanent else "EXHAUSTED"
        job.status = "FAILED"
        job.completed_at = now
    else:
        attempt.outcome = "TRANSIENT"
        attempt.delay = retry_delay(job.retry_count)
        job.status = "RETRY_WAIT"
        job.progress = 0
        job.retry_at = now + timedelta(seconds=attempt.delay)


async def finish(jid, token, *, results=None, reason=None, permanent=False):
    async with async_session.begin() as db:
        job = await db.scalar(select(Job).where(*fence(jid, token)).with_for_update())
        if not job:
            raise LostLease
        attempt = await db.get(Attempt, token)
        now = await db.scalar(select(clock))
        if not attempt or attempt.finished_at or job.lease_until <= now:
            raise LostLease
        if reason:
            fail(job, attempt, now, reason, permanent)
        else:
            if not results or len(results) != len(job.operations):
                raise ValueError("Incomplete result set")
            for result in results:
                if result.job_id != jid or not result.storage_key.startswith(
                    f"results/{jid}/{token}/"
                ):
                    raise ValueError("Unexpected attempt output")
                result.attempt_id = token
                db.add(result)
            attempt.outcome = "COMPLETED"
            attempt.finished_at = now
            job.status = "COMPLETED"
            job.completed_at = now
            job.progress = 100
            job.lease_until = None
            job.attempt_id = None
        return job
