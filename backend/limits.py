import asyncio

import redis.asyncio as redis
from config import get_settings
from fastapi import HTTPException
from models import Job
from sqlalchemy import func, select, text

settings = get_settings()


def connection():
    return redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=2,
    )


# One atomic operation across API processes. Window starts at first request.
WINDOW = """
local n=redis.call('INCR',KEYS[1])
if n==1 then redis.call('EXPIRE',KEYS[1],60) end
return {n,redis.call('TTL',KEYS[1])}
"""


async def rate(client, subject, limit, *, read_only=False):
    try:
        async with asyncio.timeout(2):
            count, ttl = await client.eval(
                WINDOW, 1, f"{settings.namespace}:rate:{subject}"
            )
    except (redis.RedisError, OSError, TimeoutError):
        if read_only:
            return
        raise HTTPException(
            503, "Admission service unavailable", headers={"Retry-After": "3"}
        )
    if count > limit:
        raise HTTPException(
            429, "Request limit exceeded", headers={"Retry-After": str(max(ttl, 1))}
        )


ACTIVE = ("QUEUED", "RETRY_WAIT", "PROCESSING")


async def serialize_admission(db):
    # Serialize only admissions. Completions and claims never increase this count.
    await db.execute(text("SELECT pg_advisory_xact_lock(1029047)"))


async def capacity(db, user_id):
    total, personal = (
        await db.execute(
            select(
                func.count(Job.id), func.count(Job.id).filter(Job.user_id == user_id)
            ).where(Job.status.in_(ACTIVE))
        )
    ).one()
    if personal >= settings.pending_limit:
        raise HTTPException(
            429, "Pending job limit reached", headers={"Retry-After": "10"}
        )
    if total >= settings.queue_capacity:
        raise HTTPException(503, "Queue at capacity", headers={"Retry-After": "10"})
