"""Local closed-loop API load, followed by equal cold-start queue drains."""

import asyncio
import io
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import time
import uuid
from pathlib import Path

import asyncpg
import httpx
import psutil
from PIL import Image

from tests.browser import start, stop
from tests.sandbox import provision

clock = time.perf_counter


def distribution(samples, seconds, errors):
    samples = sorted(samples)
    return dict(
        requests=len(samples),
        elapsed_s=round(seconds, 3),
        rps=round(len(samples) / seconds, 2),
        error_fraction=errors / len(samples),
        **{
            f"p{p}_ms": round(samples[math.ceil(len(samples) * p / 100) - 1] * 1000, 2)
            for p in (50, 95, 99)
        },
    )


async def exercise(web, conn, report):
    source = io.BytesIO()
    Image.new("RGB", (1024, 768), "teal").save(source, "PNG")
    users = []
    for _ in range(8):
        reply = await web.post(
            "auth/register",
            json={
                "email": uuid.uuid4().hex + "@example.org",
                "password": "local-only-123",
            },
        )
        headers = {
            "Authorization": "Bearer " + reply.raise_for_status().json()["access_token"]
        }
        file = await web.post(
            "files/upload",
            headers=headers,
            files={"file": ("load.png", source.getvalue(), "image/png")},
        )
        users.append((headers, file.raise_for_status().json()["id"]))
    samples = []
    errors = []

    async def read(user):
        for _ in range(125):
            then = clock()
            try:
                response = await web.get("jobs/", headers=user[0])
                if response.status_code != 200:
                    errors.append(response.status_code)
            except httpx.TransportError:
                errors.append(0)
            samples.append(clock() - then)

    then = clock()
    await asyncio.gather(*(read(u) for u in users))
    report["api"] = distribution(samples, clock() - then, len(errors))
    print(report["api"], flush=True)
    assert not errors

    async def submit(i):
        headers, fid = users[i]
        start_time = clock()
        response = await web.post(
            "jobs/",
            json={
                "file_id": fid,
                "operations": ["resize", "thumbnail"],
                "priority": ["LOW", "NORMAL", "HIGH"][i % 3],
            },
            headers={**headers, "Idempotency-Key": uuid.uuid4().hex},
        )
        return response, clock() - start_time

    baseline = None
    for size in (1, 2, 4):
        then = clock()
        replies = await asyncio.gather(*(submit(i) for i in range(8)))
        submissions = distribution(
            [t for _, t in replies],
            clock() - then,
            sum(r.status_code != 201 for r, _ in replies),
        )
        ids = [r.raise_for_status().json()["id"] for r, _ in replies]
        excess, _ = await submit(0)
        assert excess.status_code == 503 and "retry-after" in excess.headers
        workers = []
        start_time = clock()
        try:
            for _ in range(size):
                workers.append(start("worker/worker.py"))
            async with asyncio.timeout(240):
                while True:
                    rows = await conn.fetch(
                        """SELECT priority,status,worker_id,extract(epoch from a.started_at-j.created_at)::float wait_s,
                    extract(epoch from a.finished_at-a.started_at)::float service_s FROM jobs j LEFT JOIN attempts a ON j.id=a.job_id
                    WHERE j.id=ANY($1) ORDER BY a.started_at""",
                        ids,
                    )
                    assert len(rows) == 8 and all(p.poll() is None for p in workers)
                    if all(r["status"] == "COMPLETED" for r in rows):
                        break
                    await asyncio.sleep(0.1)
            seconds = clock() - start_time
            rate = 480 / seconds
            baseline = baseline or rate
            assert len({r["worker_id"] for r in rows}) == size
            order = [r["priority"] for r in rows]
            if size == 1:
                assert order == sorted(order, key=["HIGH", "NORMAL", "LOW"].index)
            report[str(size)] = {
                "submissions": submissions,
                "overload": excess.status_code,
                "order": order,
                "elapsed_s": round(seconds, 3),
                "jobs_min": round(rate, 2),
                "efficiency_pct": round(100 * rate / (baseline * size), 2),
                "wait_s": round(statistics.mean(r["wait_s"] for r in rows), 3),
                "service_s": round(statistics.mean(r["service_s"] for r in rows), 3),
            }
            print(size, report[str(size)], flush=True)
        finally:
            for proc in workers:
                stop(proc)


async def main():
    report = {
        "platform": platform.system() + " " + platform.release(),
        "python": platform.python_version(),
        "logical_cpus": os.cpu_count(),
        "memory_gib": round(psutil.virtual_memory().total / 2**30, 1),
    }
    from storage import storage

    storage.client.make_bucket(storage.bucket)
    conn = await asyncpg.connect(os.environ["DATABASE_URL"].replace("+asyncpg", ""))
    with subprocess.Popen(  # noqa: ASYNC220 - single managed test server
        [
            sys.executable,
            "-m",
            "uvicorn",
            "main:app",
            "--app-dir",
            "backend",
            "--port",
            "58089",
            "--no-access-log",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as server:
        try:
            async with httpx.AsyncClient(
                base_url="http://127.0.0.1:58089/api/", trust_env=False, timeout=30
            ) as web:
                async with asyncio.timeout(40):
                    while server.poll() is None:
                        try:
                            if (
                                await web.get("http://127.0.0.1:58089/health/ready")
                            ).status_code == 200:
                                break
                        except httpx.TransportError:
                            pass
                        await asyncio.sleep(0.2)
                    else:
                        raise RuntimeError("API failed")
                await exercise(web, conn, report)
        finally:
            stop(server)
            await conn.close()
    Path("reports/benchmark.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    sys.path.insert(0, str(Path("backend").resolve()))
    provision(7, WORKER_CONCURRENCY="1", QUEUE_CAPACITY="8", RATE_PER_MINUTE="180")
    asyncio.run(main())
