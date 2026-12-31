"""Durable job transitions projected onto disposable Redis indexes."""

import asyncio
import logging
from datetime import UTC, timedelta

from database import async_session
from models import Job, Outbox
from queue_service import (
    DELAY_KEY,
    QUEUE_KEY,
    calculate_ranking_score,
    job_number,
    member,
)
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

log = logging.getLogger(__name__)
clock = func.timezone("UTC", func.clock_timestamp())


def project(pipe, job):
    key = member(job.id)
    if job.status == "QUEUED":
        pipe.zrem(DELAY_KEY, key)
        pipe.zadd(
            QUEUE_KEY, {key: calculate_ranking_score(job.priority, job.created_at)}
        )
    elif job.status == "RETRY_WAIT":
        pipe.zrem(QUEUE_KEY, key)
        pipe.zadd(DELAY_KEY, {key: job.retry_at.replace(tzinfo=UTC).timestamp()})
    else:
        pipe.zrem(QUEUE_KEY, key)
        pipe.zrem(DELAY_KEY, key)


async def dispatch(client, job_id=None):
    """Replays always publish current state. Never acknowledge a failed pipeline."""
    async with async_session.begin() as db:
        query = (
            select(Outbox, Job)
            .join(Job, Job.id == Outbox.job_id)
            .where(Outbox.state == "PENDING", Outbox.available_at <= clock)
        )
        if job_id is not None:
            query = query.where(Job.id == job_id)
        rows = (
            await db.execute(
                query.order_by(Outbox.id).limit(32).with_for_update(skip_locked=True)
            )
        ).all()
        if not rows:
            return 0
        now = await db.scalar(select(clock))
        try:
            async with asyncio.timeout(2), client.pipeline(transaction=False) as pipe:
                for job in {job.id: job for _, job in rows}.values():
                    project(pipe, job)
                await pipe.execute()
        except (RedisError, OSError, TimeoutError):
            for event, _ in rows:
                event.failures += 1
                event.available_at = now + timedelta(
                    seconds=min(60, 2 ** min(6, event.failures - 1))
                )
            return 0
        for event, _ in rows:
            event.state = "PUBLISHED"
            event.published_at = now
        return len(rows)


async def publish_after_commit(client, job_id):
    # The worker dispatcher also runs independently of request lifetimes.
    try:
        await dispatch(client, job_id)
    except SQLAlchemyError:
        log.warning("Dispatch deferred for job %s", job_id)


async def promote(client):
    async with async_session.begin() as db:
        now = await db.scalar(select(clock))
        # Delayed set is a wake-up index. The database deadline remains authoritative.
        due = await client.zrangebyscore(
            DELAY_KEY, "-inf", now.replace(tzinfo=UTC).timestamp(), start=0, num=64
        )
        ids = []
        for value in due:
            try:
                ids.append(job_number(value))
            except ValueError:
                await client.zrem(DELAY_KEY, value)
        if not ids:
            return 0
        jobs = (
            await db.scalars(
                select(Job)
                .where(Job.id.in_(ids), Job.status == "RETRY_WAIT", Job.retry_at <= now)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for job in jobs:
            job.status = "QUEUED"
            job.retry_at = None
        return len(jobs)


async def reconcile(client):
    """Repair missing, wrong-score and stale entries without flushing a shared Redis."""
    cursor = 0
    while True:
        async with async_session.begin() as db:
            jobs = (
                await db.scalars(
                    select(Job)
                    .where(Job.id > cursor, Job.status.in_(["QUEUED", "RETRY_WAIT"]))
                    .order_by(Job.id)
                    .limit(100)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            if not jobs:
                break
            async with client.pipeline(transaction=False) as pipe:
                for job in jobs:
                    project(pipe, job)
                await pipe.execute()
            cursor = jobs[-1].id
    for key, expected in [(QUEUE_KEY, "QUEUED"), (DELAY_KEY, "RETRY_WAIT")]:
        cursor = 0
        while True:
            cursor, entries = await client.zscan(key, cursor, count=100)
            ids = {}
            for raw, _ in entries:
                try:
                    ids[job_number(raw)] = raw
                except ValueError:
                    await client.zrem(key, raw)
            if ids:
                async with async_session.begin() as db:
                    # A concurrent state change creates another durable event.
                    valid = set(
                        await db.scalars(
                            select(Job.id).where(
                                Job.id.in_(ids), Job.status == expected
                            )
                        )
                    )
                    stale = [raw for jid, raw in ids.items() if jid not in valid]
                    if stale:
                        await client.zrem(key, *stale)
            if not cursor:
                break
