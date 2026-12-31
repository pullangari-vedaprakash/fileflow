"""Run serially on the disposable compose.test.yaml project only."""

import asyncio
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import asyncpg
import httpx

from tests.browser import server, start, stop
from tests.cluster import wait_for
from tests.sandbox import provision


def postgres(action):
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
            "postgres",
        ],
        check=True,
        timeout=60,
    )


async def run():
    from io import BytesIO

    from limits import connection
    from PIL import Image
    from queue_service import QUEUE_KEY
    from storage import storage

    storage.client.make_bucket(storage.bucket)
    api = server()
    worker = None
    try:
        async with httpx.AsyncClient(
            base_url="http://127.0.0.1:58080/", trust_env=False, timeout=8
        ) as web:

            async def ready():
                return (await web.get("health/ready")).status_code == 200

            assert await ready()
            user = await web.post(
                "api/auth/register",
                json={
                    "email": uuid.uuid4().hex + "@example.org",
                    "password": "test-only-123",
                },
            )
            headers = {"Authorization": "Bearer " + user.json()["access_token"]}
            img = BytesIO()
            Image.new("RGB", (256, 128)).save(img, "PNG")
            file = await web.post(
                "api/files/upload",
                headers=headers,
                files={"file": ("test.png", img.getvalue(), "image/png")},
            )
            job = await web.post(
                "api/jobs/",
                headers=headers,
                json={"file_id": file.json()["id"], "operations": ["resize"]},
            )
            jid = job.json()["id"]
            t = time.perf_counter()
            try:
                postgres("stop")
                assert (await web.get("health/live")).status_code == 200
                assert (await web.get("health/ready")).status_code == 503
                assert (await web.get("api/jobs/", headers=headers)).status_code == 503
            finally:
                resumed = time.perf_counter()
                postgres("start")
            await wait_for(ready)
            assert (await web.get(f"api/jobs/{jid}", headers=headers)).json()[
                "status"
            ] == "QUEUED"
            print(
                "Postgres stop to persisted read",
                round(time.perf_counter() - t, 3),
                "start to persisted read",
                round(time.perf_counter() - resumed, 3),
                flush=True,
            )
            conn = await asyncpg.connect(
                os.environ["DATABASE_URL"].replace("+asyncpg", "")
            )
            cache = connection()
            try:
                # Recreate the publication-before-ack window. Restart a standalone dispatcher twice.
                async def deliver():
                    proc = start("-m", "tests.faults", "dispatch")
                    try:
                        assert await asyncio.to_thread(proc.wait, 40) == 0
                    finally:
                        stop(proc)

                await cache.delete(QUEUE_KEY)
                for _ in range(2):
                    await conn.execute(
                        "UPDATE outbox SET state='PENDING',published_at=NULL WHERE job_id=$1",
                        jid,
                    )
                    t = time.perf_counter()
                    await deliver()
                    assert await cache.zcard(QUEUE_KEY) == 1
                    assert (
                        await conn.fetchval(
                            "SELECT state FROM outbox WHERE job_id=$1", jid
                        )
                        == "PUBLISHED"
                    )
                    print(
                        "dispatcher restart to published seconds",
                        round(time.perf_counter() - t, 3),
                        flush=True,
                    )
                worker = start("worker/worker.py")

                async def complete():
                    return (
                        await conn.fetchval("SELECT status FROM jobs WHERE id=$1", jid)
                        == "COMPLETED"
                    )

                await wait_for(complete)
                assert (
                    await conn.fetchval(
                        "SELECT count(*) FROM attempts WHERE job_id=$1", jid
                    )
                    == 1
                )
                assert (
                    await conn.fetchval(
                        "SELECT count(*) FROM results WHERE job_id=$1", jid
                    )
                    == 1
                )
                print(
                    "duplicate replay through single result seconds",
                    round(time.perf_counter() - t, 3),
                    flush=True,
                )
            finally:
                await conn.close()
                await cache.aclose()
    finally:
        stop(worker)
        stop(api)


async def dispatch_once():
    from database import engine
    from delivery import dispatch
    from limits import connection

    client = connection()
    assert await dispatch(client) == 1
    await client.aclose()
    await engine.dispose()


if __name__ == "__main__":
    sys.path.insert(0, str(Path("backend").resolve()))
    if sys.argv[1:] == ["dispatch"]:
        assert (
            os.environ.get("FILEFLOW_TEST") == "1"
            and "@127.0.0.1:55439/ff" in os.environ["DATABASE_URL"]
            and os.environ["REDIS_URL"] == "redis://127.0.0.1:56389/8"
        )
        asyncio.run(dispatch_once())
    else:
        provision(8)
        asyncio.run(run())
