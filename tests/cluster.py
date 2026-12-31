"""Local destructive scenarios target only the dedicated redis-fault Compose service."""

import asyncio
import socket
import subprocess
import sys
import time
import uuid
from io import BytesIO
from pathlib import Path

import httpx
import psutil
from PIL import Image
from sqlalchemy import select

from tests.browser import start, stop
from tests.sandbox import provision


def fault(action):
    subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            "compose.local.env",
            "-p",
            "fileflow-tests",
            "-f",
            "compose.test.yaml",
            action,
            "redis-fault",
        ],
        check=True,
        timeout=45,
    )


async def wait_for(check, seconds=75):
    async with asyncio.timeout(seconds):
        while True:
            result = await check()
            if result:
                return result
            await asyncio.sleep(0.15)


def kill_tree(proc):
    children = psutil.Process(proc.pid).children(recursive=True)
    for child in reversed(children):
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    if proc.poll() is None:
        proc.kill()
    proc.wait(10)
    psutil.wait_procs(children, timeout=5)


async def run(processes):
    from database import async_session, engine
    from delivery import dispatch
    from limits import connection
    from models import Attempt, File, Job, Outbox, ProcessingResult, User, Worker
    from queue_service import QUEUE_KEY, member
    from storage import storage

    storage.client.make_bucket(storage.bucket)
    urls = []
    async with httpx.AsyncClient(timeout=8, trust_env=False) as web:
        for port in (58084, 58085):
            with socket.socket() as probe:
                probe.settimeout(0.2)
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    raise RuntimeError("Occupied API port")
            server = start(
                "-m", "uvicorn", "main:app", "--app-dir", "backend", "--port", str(port)
            )
            processes.append(server)
            url = f"http://127.0.0.1:{port}/"

            async def online(server=server, url=url):
                if server.poll() is not None:
                    raise RuntimeError("API exited")
                try:
                    return (await web.get(url)).json().get("service") == "FileFlow API"
                except httpx.TransportError:
                    return False

            await wait_for(online)
            urls.append(url + "api/")
        reply = await web.post(
            urls[0] + "auth/register",
            json={"email": uuid.uuid4().hex + "@example.org", "password": "only-local"},
        )
        headers = {"Authorization": "Bearer " + reply.json()["access_token"]}
        statuses = []
        for index in (0, 1, 0, 1):
            response = await web.get(urls[index] + "auth/me", headers=headers)
            statuses.append(response.status_code)
        assert statuses == [200, 200, 200, 429] and response.headers["retry-after"]
        print("Two independent API processes, shared limit", statuses, flush=True)
        for api in processes:
            stop(api)

    image = BytesIO()
    Image.new("RGB", (1800, 1200), "teal").save(image, format="PNG")
    data = image.getvalue()
    storage.upload_file("source.png", BytesIO(data), len(data), "image/png")
    async with async_session.begin() as db:
        user = await db.scalar(select(User))
        file = File(
            user_id=user.id,
            storage_key="source.png",
            original_name="source.png",
            extension=".png",
        )
        db.add(file)
        await db.flush()
        spec = {
            "user_id": user.id,
            "file_id": file.id,
            "operations": ["resize", "thumbnail"],
        }
        lost = Job(**spec)
        db.add(lost)

    client = connection()
    assert await dispatch(client) == 1
    assert await client.zscore(QUEUE_KEY, member(lost.id)) is not None
    redis_start = time.perf_counter()
    fault("stop")
    try:
        async with async_session.begin() as db:
            pending = Job(**spec)
            db.add(pending)
        assert await dispatch(client) == 0
        async with async_session() as db:
            event = await db.scalar(select(Outbox).where(Outbox.job_id == pending.id))
            assert event.state == "PENDING" and event.failures == 1
    finally:
        fault("start")

    async def redis_up():
        from redis.exceptions import RedisError

        try:
            return await client.ping()
        except RedisError:
            return False

    await wait_for(redis_up)
    print(
        "Redis stop through ping seconds",
        round(time.perf_counter() - redis_start, 3),
        flush=True,
    )
    assert await client.zscore(QUEUE_KEY, member(lost.id)) is None
    print(
        "Confirmed queue loss and durable failed dispatch during Redis stop", flush=True
    )

    async def many(statement):
        async with async_session() as db:
            return (await db.scalars(statement)).all()

    def launch():
        proc = start("worker/worker.py")
        processes.append(proc)
        return proc

    async def workers():
        return await many(select(Worker.id).where(Worker.status.in_(["IDLE", "BUSY"])))

    dispatch_start = time.perf_counter()
    first = launch()
    first_id = (await wait_for(workers))[0]

    async def claimed():
        return await many(select(Job).where(Job.status == "PROCESSING"))

    abandoned = (await wait_for(claimed))[0]
    print(
        "coordinator start to claim seconds",
        round(time.perf_counter() - dispatch_start, 3),
        flush=True,
    )
    killed = time.perf_counter()
    kill_tree(first)
    print("Killed live worker with job", abandoned.id, flush=True)
    second = launch()

    async def recovered():
        jobs = await many(select(Job))
        return len(jobs) == 2 and all(j.status == "COMPLETED" for j in jobs)

    await wait_for(recovered)
    print(
        "kill to both jobs complete seconds",
        round(time.perf_counter() - killed, 3),
        "Redis stop through both complete",
        round(time.perf_counter() - redis_start, 3),
        flush=True,
    )
    attempts = await many(
        select(Attempt)
        .where(Attempt.job_id == abandoned.id)
        .order_by(Attempt.started_at)
    )
    old, new = attempts
    assert old.reason == "Execution lease expired" and old.worker_id == first_id
    assert new.worker_id != first_id and new.outcome == "COMPLETED"
    assert (new.started_at - old.finished_at).total_seconds() >= old.delay
    assert (await many(select(Worker.status).where(Worker.id == first_id))) == ["DEAD"]
    assert not await many(
        select(Outbox.id).where(
            Outbox.job_id == pending.id,
            Outbox.failures > 0,
            Outbox.state != "PUBLISHED",
        )
    )
    print("Recovered via lease expiry; database retry deadline respected", flush=True)
    third = launch()

    async def pool():
        return len(await workers()) == 2

    await wait_for(pool)
    async with async_session.begin() as db:
        db.add_all([Job(**spec) for _ in range(4)])

    async def completed():
        return len(await many(select(Job.id).where(Job.status == "COMPLETED"))) == 6

    await wait_for(completed)
    rows = await many(
        select(Attempt).where(
            Attempt.outcome == "COMPLETED", Attempt.job_id > pending.id
        )
    )
    assert any(
        a.worker_id != b.worker_id
        and a.started_at < b.finished_at
        and b.started_at < a.finished_at
        for a in rows
        for b in rows
    )
    outputs = await many(select(ProcessingResult))
    assert len(outputs) == len({(r.job_id, r.type) for r in outputs}) == 12
    for row in outputs:
        with Image.open(BytesIO(storage.download_file(row.storage_key))) as img:
            img.verify()
    assert second.poll() is None and third.poll() is None
    print(
        "Restarted pool, overlapping workers, 6 completed jobs and 12 distinct decodable outputs",
        flush=True,
    )
    stop(second)
    stop(third)
    from config import get_settings

    from worker import FileFlowWorker

    get_settings().worker_concurrency = 2
    local = FileFlowWorker()
    async with async_session.begin() as db:
        batch = [Job(**spec) for _ in range(3)]
        db.add_all(batch)

    async def both_busy():
        return len(local.active) == 2

    async with asyncio.timeout(60):
        task = asyncio.create_task(local.run())
        try:
            await wait_for(both_busy, 30)
        finally:
            local.stop.set()
            await task
    states = await many(select(Job.status).where(Job.id.in_([j.id for j in batch])))
    assert sorted(states) == ["COMPLETED", "COMPLETED", "QUEUED"]
    assert await many(select(Worker.status).where(Worker.id == local.worker_id)) == [
        "OFFLINE"
    ]
    print(
        "Graceful drain: both active slots completed, third job stayed queued and worker went offline",
        flush=True,
    )
    await client.aclose()
    await engine.dispose()


def main():
    sys.path.insert(0, str(Path("worker").resolve()))
    sys.path.insert(0, str(Path("backend").resolve()))
    provision(
        6,
        REDIS_URL="redis://127.0.0.1:56390/0",
        LEASE_SECONDS="4",
        WORKER_CONCURRENCY="1",
        RATE_PER_MINUTE="3",
        RETRY_BASE="0.4",
    )
    processes = []
    try:
        asyncio.run(run(processes))
    finally:
        for proc in processes:
            stop(proc)


if __name__ == "__main__":
    main()
