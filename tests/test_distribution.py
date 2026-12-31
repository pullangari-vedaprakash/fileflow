import asyncio
import uuid
from datetime import timedelta
from io import BytesIO

import httpx
import leases
import pytest
from cleanup import cleanup
from config import get_settings
from database import async_session
from delivery import dispatch, promote, reconcile
from main import app
from models import Attempt, File, Garbage, Job, Outbox, ProcessingResult, utc_now
from PIL import Image
from queue_service import DELAY_KEY, QUEUE_KEY, dequeue_job, enqueue_job, member
from recovery import recover
from routers.files import cache_key
from sqlalchemy import func, select, update
from storage import storage

from tests.test_phase_one import account
from worker import FileFlowWorker

settings = get_settings()


def image():
    stream = BytesIO()
    Image.new("RGB", (72, 48), "orange").save(stream, format="PNG")
    return stream.getvalue()


@pytest.fixture
async def user():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/"
    ) as client:
        headers = await account(client)
        uploaded = await client.post(
            "files/upload",
            headers=headers,
            files={"file": ("orange.png", image(), "image/png")},
        )
        assert uploaded.status_code == 201
        yield (
            client,
            headers,
            {"file_id": uploaded.json()["id"], "operations": ["resize"]},
        )


async def submit(user, key=None):
    c, h, spec = user
    if key:
        h = {**h, "Idempotency-Key": key}
    return await c.post("jobs/", headers=h, json=spec)


async def test_duplicate_claim_and_fence(user):
    c, h, spec = user
    replies = await asyncio.gather(*(submit(user, "test") for _ in range(8)))
    assert {r.status_code for r in replies} == {201}
    ids = {r.json()["id"] for r in replies}
    assert len(ids) == 1
    jid = ids.pop()
    assert (
        await submit((c, h, {**spec, "priority": "HIGH"}), "test")
    ).status_code == 409
    claims = await asyncio.gather(*(leases.claim(jid, str(i)) for i in range(8)))
    (winner,) = [job for job in claims if job]
    token = winner.attempt_id
    async with async_session.begin() as db:
        assert (
            await db.scalar(select(func.count(Attempt.id)).where(Attempt.job_id == jid))
            == 1
        )
        (await db.get(Job, jid)).lease_until = utc_now() - timedelta(seconds=2)
    await leases.renew([token])
    with pytest.raises(leases.LostLease):
        await leases.progress(jid, token, 67)
    await asyncio.gather(recover(), recover())
    async with async_session() as db:
        assert (await db.get(Job, jid)).retry_count == 1
    await asyncio.sleep(0.15)
    await dispatch(app.state.redis, jid)
    await promote(app.state.redis)
    winner = await leases.claim(jid, "new-owner")
    assert winner and winner.attempt_id != token
    with pytest.raises(leases.LostLease):
        await leases.finish(jid, token, reason="stale")

    def result(t):
        return ProcessingResult(
            job_id=jid, type="resized", storage_key=f"results/{jid}/{t}/x.jpg"
        )

    with pytest.raises(leases.LostLease):
        await leases.finish(jid, token, results=[result(token)])
    with pytest.raises(ValueError):
        await leases.finish(jid, winner.attempt_id, results=[result(token)])
    await leases.finish(jid, winner.attempt_id, results=[result(winner.attempt_id)])
    with pytest.raises(leases.LostLease):
        await leases.finish(jid, winner.attempt_id, results=[result(winner.attempt_id)])
    async with async_session() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(ProcessingResult)
                .where(ProcessingResult.job_id == jid)
            )
            == 1
        )
    assert (await submit(user, "test")).json()["status"] == "COMPLETED"


async def test_cancel_claim_races(user):
    c, h, _ = user
    for i in range(8):
        jid = (await submit(user, str(i))).json()["id"]
        response, claim = await asyncio.gather(
            c.post(f"jobs/{jid}/cancel", headers=h), leases.claim(jid, "race")
        )
        assert (response.status_code == 200) == (claim is None)
        if claim:
            assert response.status_code == 400
            await leases.finish(
                jid, claim.attempt_id, reason="terminal", permanent=True
            )
        else:
            assert (await c.get(f"jobs/{jid}", headers=h)).json()[
                "status"
            ] == "CANCELLED"


async def test_admission_and_unkeyed(user, monkeypatch):
    monkeypatch.setattr(settings, "pending_limit", 2)
    first, second = await asyncio.gather(submit(user), submit(user))
    assert first.json()["id"] == second.json()["id"]
    accepted, rejected = sorted(
        await asyncio.gather(submit(user, "a"), submit(user, "b")),
        key=lambda r: r.status_code,
    )
    assert (
        accepted.status_code == 201
        and rejected.status_code == 429
        and rejected.headers["retry-after"]
    )
    monkeypatch.setattr(settings, "pending_limit", 100)
    monkeypatch.setattr(settings, "queue_capacity", 1)
    overloaded = await submit(user, "c")
    assert overloaded.status_code == 503 and overloaded.headers["retry-after"]
    assert (await submit(user)).json()["id"] == first.json()["id"]


async def test_outbox_atomicity_and_repair(user):
    c, h, spec = user
    client = app.state.redis
    async with async_session() as db:
        file = await db.get(File, spec["file_id"])
        row = Job(user_id=file.user_id, **spec)
        db.add(row)
        await db.flush()
        jid = row.id
        assert await db.scalar(select(Outbox.id).where(Outbox.job_id == jid))
        await db.rollback()
        assert not await db.scalar(select(Outbox.id).where(Outbox.job_id == jid))
    jid = (await submit(user)).json()["id"]
    async with async_session.begin() as db:
        await db.execute(
            update(Outbox).where(Outbox.job_id == jid).values(state="PENDING")
        )
    counts = await asyncio.gather(*(dispatch(client, jid) for _ in range(6)))
    assert sum(counts) == 1
    # Simulate lost pop before PostgreSQL claim, missing queue, bad scores and foreign members.
    await client.zrem(QUEUE_KEY, member(jid))
    await client.zadd(DELAY_KEY, {member(jid): 1})
    await client.zadd(QUEUE_KEY, {"broken": 123, member(2147483647): 5})
    await reconcile(client)
    assert await client.zscore(QUEUE_KEY, member(jid)) is not None
    assert await client.zscore(DELAY_KEY, member(jid)) is None
    assert await client.zscore(QUEUE_KEY, "broken") is None
    assert await client.zscore(QUEUE_KEY, member(2147483647)) is None
    assert (await c.post(f"jobs/{jid}/cancel", headers=h)).status_code == 200
    await client.zadd(QUEUE_KEY, {member(jid): 55})
    await reconcile(client)
    assert await client.zscore(QUEUE_KEY, member(jid)) is None


async def test_real_redis_fairness():
    import redis.asyncio as redis

    # Only this test uses database 11 on the isolated Redis service.
    async with redis.from_url(
        "redis://127.0.0.1:56389/11", decode_responses=True
    ) as client:
        now = utc_now()
        await enqueue_job(client, 1, "LOW", now)
        for second in range(1, 83):
            await enqueue_job(
                client, second + 1, "HIGH", now + timedelta(seconds=second)
            )
            if (await dequeue_job(client))[0] == 1:
                break
        assert second == 80
        await dequeue_job(client)
        for i in (22, 21, 20):
            await enqueue_job(client, i, "HIGH", now)
        assert sorted(
            item[0]
            for item in await asyncio.gather(*(dequeue_job(client) for _ in range(3)))
        ) == [20, 21, 22]
        assert await client.zcard(QUEUE_KEY) == 0
        for i in (22, 21, 20):
            await enqueue_job(client, i, "NORMAL", now)
        assert [(await dequeue_job(client))[0] for _ in range(3)] == [20, 21, 22]


def test_backoff(monkeypatch):
    monkeypatch.setattr(settings, "retry_base", 2)
    monkeypatch.setattr(settings, "retry_cap", 10)
    assert [leases.retry_delay(i, lambda a, b: b) for i in range(1, 6)] == [
        2,
        4,
        8,
        10,
        10,
    ]
    assert all(4 <= leases.retry_delay(3) <= 8 for _ in range(100))


async def test_cache_dedup_owner_and_cleanup(user):
    c, h, spec = user
    uid = (await c.get("auth/me", headers=h)).json()["id"]
    assert (await c.get("files/count", headers=h)).json()["count"] == 1
    assert 0 < await app.state.redis.ttl(cache_key(uid)) <= settings.cache_seconds

    async def upload(headers):
        return (
            await c.post(
                "files/upload",
                headers=headers,
                files={"file": ("orange.png", image(), "image/png")},
            )
        ).json()["id"]

    assert await asyncio.gather(upload(h), upload(h)) == [spec["file_id"]] * 2
    b = await account(c)
    assert (await c.get("files/count", headers=b)).json()["count"] == 0
    assert await upload(b) != spec["file_id"]
    assert (await c.get("files/count", headers=b)).json()["count"] == 1
    assert (await c.delete(f"files/{spec['file_id']}", headers=h)).status_code == 204
    assert not await app.state.redis.exists(cache_key(uid))
    key = "staging/" + str(uid) + "/" + str(uuid.uuid4())
    storage.upload_file(key, BytesIO(b"test"), 4)
    async with async_session.begin() as db:
        db.add(Garbage(key=key, due=utc_now()))
    await cleanup()
    assert not list(storage.client.list_objects(storage.bucket, prefix=key))


async def test_permanent_dlq_and_attempt_cleanup(user):
    c, h, spec = user
    jid = (await submit(user)).json()["id"]
    async with async_session() as db:
        key = (await db.get(File, spec["file_id"])).storage_key
    storage.upload_file(key, BytesIO(b"broken"), 6)
    worker = FileFlowWorker()
    await worker.process_single_job(jid)
    await worker.client.aclose()
    failures = (await c.get("jobs/?state=FAILED", headers=h)).json()
    assert [j["id"] for j in failures] == [jid]
    path = f"jobs/{jid}/attempts"
    (attempt,) = (await c.get(path, headers=h)).json()
    assert attempt["outcome"] == "PERMANENT" and attempt["reason"]
    assert (await c.get(path, headers=await account(c))).status_code == 404
    orphan = f"results/{jid}/{attempt['id']}/abandoned"
    storage.upload_file(orphan, BytesIO(b"test"), 4)
    async with async_session.begin() as db:
        (await db.get(Attempt, attempt["id"])).finished_at = utc_now() - timedelta(
            days=2
        )
    await cleanup()
    assert not list(storage.client.list_objects(storage.bucket, prefix=orphan))


async def test_heartbeat_renewal_and_nonblocking_delay(user, monkeypatch):
    from delivery import clock
    from heartbeat import heartbeat
    from models import Worker

    c, h, _ = user
    jid = (await submit(user, "delay")).json()["id"]
    owner = await leases.claim(jid, "timer")
    async with async_session.begin() as db:
        await db.execute(
            update(Job)
            .where(Job.id == jid)
            .values(lease_until=clock + timedelta(seconds=2))
        )
    await heartbeat("timer", {owner.attempt_id: jid})
    async with async_session() as db:
        assert (await db.get(Job, jid)).lease_until > utc_now() + timedelta(seconds=10)
        assert (await db.get(Worker, "timer")).status == "BUSY"
    monkeypatch.setattr(settings, "retry_base", 60)
    await leases.finish(jid, owner.attempt_id, reason="Temporary storage failure")
    await dispatch(app.state.redis, jid)
    assert await app.state.redis.zscore(DELAY_KEY, member(jid))
    assert not await app.state.redis.zscore(QUEUE_KEY, member(jid))
    await promote(app.state.redis)
    assert not await leases.claim(jid, "early")
    fresh = (await submit(user, "ready")).json()["id"]
    assert await app.state.redis.zscore(QUEUE_KEY, member(fresh))
    assert await leases.claim(fresh, "available")
    assert (await c.get(f"jobs/{jid}", headers=h)).json()["status"] == "RETRY_WAIT"


async def test_cache_offline_and_admission_failure(user, monkeypatch):
    import redis.asyncio as redis

    c, h, _ = user
    async with redis.from_url(
        "redis://127.0.0.1:1", socket_connect_timeout=0.2
    ) as offline:
        monkeypatch.setattr(app.state, "redis", offline)
        assert (await c.get("files/count", headers=h)).json()["count"] == 1
        rejected = await submit(user)
        assert rejected.status_code == 503 and rejected.headers["retry-after"]


async def test_outage_after_admission(user, monkeypatch):
    import redis.asyncio as redis
    from routers import jobs

    # Cut only the publisher connection. The request still passes real Redis admission.
    async with redis.from_url(
        "redis://127.0.0.1:1", socket_connect_timeout=0.2
    ) as offline:
        monkeypatch.setattr(jobs, "redis_client", offline)
        response = await submit(user, "network-loss")
    assert response.status_code == 201 and response.json()["status"] == "QUEUED"
    jid = response.json()["id"]
    async with async_session.begin() as db:
        event = await db.scalar(select(Outbox).where(Outbox.job_id == jid))
        assert event.state == "PENDING" and event.failures == 1
        event.available_at = utc_now()
    assert await dispatch(app.state.redis, jid) == 1
    assert await app.state.redis.zscore(QUEUE_KEY, member(jid))
    assert (await submit(user, "network-loss")).json()["id"] == jid


async def test_limits_and_session_headers(user):
    c, h, _ = user
    assert (
        await c.post(
            "files/presign", headers=h, json={"name": "big.png", "size": 51 * 1024**2}
        )
    ).status_code == 422
    assert (await c.post("jobs/", headers=h, content=b"x" * 66000)).status_code == 413
    assert (await submit(user, "bad key")).status_code == 422
    assert (await c.get("jobs/?limit=101", headers=h)).status_code == 422
    response = await c.post("auth/refresh")
    assert "httponly" in response.headers["set-cookie"].lower()
    assert response.headers["cache-control"] == "no-store"


async def test_missing_legacy_input_is_terminal(user, monkeypatch):
    client, headers, _ = user
    jid = (await submit(user)).json()["id"]
    async with async_session.begin() as db:
        job = await db.get(Job, jid)
        job.status = "FAILED"
        job.error_message = "INPUT_NOT_FOUND"
    assert (await client.post(f"jobs/{jid}/retry", headers=headers)).status_code == 409
    worker = FileFlowWorker()
    monkeypatch.setattr(settings, "debug", False)
    with pytest.raises(RuntimeError, match="Managed worker disabled"):
        await worker.run()
    await worker.client.aclose()


async def test_notification_outage_keeps_rest_fallback(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from redis.exceptions import RedisError

    worker = FileFlowWorker()
    monkeypatch.setattr(worker.client, "publish", AsyncMock(side_effect=RedisError()))
    await worker.notify(
        SimpleNamespace(
            id=1, user_id=1, status="PROCESSING", progress=20, error_message=None
        )
    )
    await worker.client.aclose()
