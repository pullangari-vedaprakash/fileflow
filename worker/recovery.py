from datetime import timedelta

from config import get_settings
from database import async_session
from delivery import clock
from leases import fail
from models import Attempt, Job, Worker
from sqlalchemy import select, update
from telemetry import event


async def recover():
    async with async_session.begin() as db:
        now = await db.scalar(select(clock))
        await db.execute(
            update(Worker)
            .where(
                Worker.status.in_(["IDLE", "BUSY"]),
                Worker.last_heartbeat
                < now - timedelta(seconds=get_settings().lease_seconds),
            )
            .values(status="DEAD", current_job_id=None)
        )
        rows = (
            await db.execute(
                select(Job, Attempt)
                .join(Attempt, Attempt.id == Job.attempt_id)
                .where(
                    Job.status == "PROCESSING",
                    Job.lease_until <= now,
                    Attempt.finished_at.is_(None),
                )
                .order_by(Job.lease_until)
                .limit(50)
                .with_for_update(skip_locked=True, of=Job)
            )
        ).all()
        for job, attempt in rows:
            fail(job, attempt, now, "Execution lease expired")
            event(
                "lease_expired",
                job_id=job.id,
                worker_id=attempt.worker_id,
                attempt_id=attempt.id,
            )
        return len(rows)
