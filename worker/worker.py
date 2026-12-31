import asyncio
import json
import signal
import sys
import time
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import leases
from config import get_settings
from database import async_session, engine, init_db
from heartbeat import heartbeat
from limits import connection
from models import File
from queue_service import CHANNEL, dequeue_job
from redis.exceptions import RedisError
from runner import PermanentFailure, execute
from scheduler import coordinate
from sqlalchemy.exc import SQLAlchemyError

settings = get_settings()
from telemetry import event


class FileFlowWorker:
    def __init__(self, worker_id=None):
        self.worker_id = worker_id or f"worker-{uuid4().hex}"
        self.active = {}
        self.client = connection()
        self.stop = asyncio.Event()

    async def notify(self, job):
        payload = {
            "type": "job_update",
            "job_id": job.id,
            "user_id": job.user_id,
            "status": job.status,
            "progress": job.progress,
            "error": job.error_message,
        }
        try:
            async with asyncio.timeout(1):
                await self.client.publish(CHANNEL, json.dumps(payload))
        except (RedisError, TimeoutError, OSError):
            event("progress_deferred", job_id=job.id, worker_id=self.worker_id)

    async def claim_job_atomically(self, job_id):
        return await leases.claim(job_id, self.worker_id)

    async def process_single_job(self, job_id):
        job = await self.claim_job_atomically(job_id)
        if not job:
            return
        token = job.attempt_id
        self.active[token] = job_id
        started = time.perf_counter()
        context = {
            "job_id": job_id,
            "attempt_id": token,
            "worker_id": self.worker_id,
            "operation": job.operations,
            "correlation_id": f"job-{job_id}",
        }
        event("claim", **context)
        try:
            await self.notify(job)
            async with async_session() as db:
                file = await db.get(File, job.file_id)

            async def report(value):
                await leases.progress(job_id, token, value)
                job.progress = value
                await self.notify(job)

            try:
                if not file or file.deleted or file.user_id != job.user_id:
                    raise PermanentFailure
                outputs = await execute(job, file, report, settings.processing_timeout)
            except (
                PermanentFailure,
                TimeoutError,
                ValueError,
                OSError,
                RuntimeError,
            ) as exc:
                permanent = isinstance(exc, PermanentFailure)
                reason = (
                    "Invalid or unsupported input"
                    if permanent
                    else (
                        "Time limit exceeded"
                        if isinstance(exc, TimeoutError)
                        else "Processor or storage unavailable"
                    )
                )
                final = await leases.finish(
                    job_id, token, reason=reason, permanent=permanent
                )
            else:
                final = await leases.finish(job_id, token, results=outputs)
            event(
                "finish",
                **context,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                status=final.status,
                error=final.error_message,
            )
            await self.notify(final)
        except leases.LostLease:
            event("stale_attempt", **context)
        finally:
            self.active.pop(token, None)

    async def consume(self):
        while not self.stop.is_set():
            try:
                item = await dequeue_job(self.client)
                if item:
                    await self.process_single_job(item[0])
                    continue
            except (SQLAlchemyError, RedisError, OSError, TimeoutError) as exc:
                event(
                    "consumer_retry", worker_id=self.worker_id, error=type(exc).__name__
                )
            try:
                await asyncio.wait_for(self.stop.wait(), settings.idle_poll_seconds)
            except TimeoutError:
                pass

    async def maintain(self):
        while True:
            try:
                await heartbeat(self.worker_id, self.active)
            except (SQLAlchemyError, OSError, TimeoutError):
                event("heartbeat_error", worker_id=self.worker_id)
            await asyncio.sleep(settings.lease_seconds / 3)

    async def run(self):
        if not settings.debug and not settings.managed_worker_enabled:
            raise RuntimeError("Managed worker disabled pending cutover approval")
        await init_db()
        await heartbeat(self.worker_id, {})
        try:
            async with asyncio.TaskGroup() as group:
                pulse = group.create_task(self.maintain())
                group.create_task(coordinate(self.client, self.stop))
                consumers = [
                    group.create_task(self.consume())
                    for _ in range(settings.worker_concurrency)
                ]
                await self.stop.wait()
                await asyncio.gather(*consumers)
                pulse.cancel()
        finally:
            await self.client.aclose()
            await heartbeat(self.worker_id, {}, offline=True)
            await engine.dispose()


async def main():
    worker = FileFlowWorker()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: worker.stop.set())
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
