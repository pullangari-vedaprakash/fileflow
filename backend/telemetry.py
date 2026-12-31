"""Bounded process metrics and a single durable operational snapshot."""

import asyncio
import json
import logging
import secrets
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from config import get_settings
from database import engine, init_db
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from prometheus_client import (
    CollectorRegistry,
    Histogram,
    ProcessCollector,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily
from sqlalchemy import text
from storage import storage

router = APIRouter()
registry = CollectorRegistry()
ProcessCollector(registry=registry)
latency = Histogram(
    "fileflow_api_duration_seconds",
    "Time to response headers",
    ["status_class"],
    registry=registry,
)
counts = Counter()
elapsed = 0.0
logger = logging.getLogger("fileflow")
logger.setLevel(logging.INFO)
logger.propagate = False
logger.addHandler(logging.StreamHandler())


def event(name, **fields):
    logger.info(
        json.dumps(dict(time=datetime.now(UTC).isoformat(), event=name, **fields))
    )


def correlation(raw):
    try:
        return UUID(raw).hex
    except (ValueError, TypeError):
        return uuid4().hex


async def observe(request, call_next):
    global elapsed
    start = time.perf_counter()
    request_id = uuid4().hex
    cid = correlation(request.headers.get("x-correlation-id", ""))
    request.state.correlation = cid
    code = 500
    try:
        response = await call_next(request)
        code = response.status_code
        response.headers.update({"X-Request-ID": request_id, "X-Correlation-ID": cid})
        return response
    finally:
        duration = time.perf_counter() - start
        group = f"{code // 100}xx"
        counts[group] += 1
        elapsed += duration
        latency.labels(group).observe(duration)
        event(
            "request",
            request_id=request_id,
            correlation_id=cid,
            job_id=getattr(request.state, "job", None),
            job_correlation_id=f"job-{request.state.job}"
            if hasattr(request.state, "job")
            else None,
            operation=getattr(request.scope.get("route"), "name", "unmatched"),
            duration_ms=round(duration * 1000, 2),
            status=code,
            error=group if code >= 400 else None,
        )


async def authorize(request: Request):
    token = get_settings().monitor_token
    supplied = request.headers.get("authorization", "")
    if not token or not secrets.compare_digest(
        supplied.encode(), ("Bearer " + token).encode()
    ):
        raise HTTPException(
            403, "Operator access required", headers={"Cache-Control": "no-store"}
        )


@router.get("/health/live")
async def live():
    return {"status": "live"}


@router.get("/health/ready")
async def ready(request: Request):
    try:
        async with asyncio.timeout(3):
            await init_db()
            if not await request.app.state.redis.ping() or not await asyncio.to_thread(
                storage.client.bucket_exists, storage.bucket
            ):
                raise RuntimeError
    except Exception as exc:  # noqa: BLE001 - fail closed for any probe failure
        event("readiness_failed", error=type(exc).__name__)
        return JSONResponse({"status": "unavailable"}, 503)
    return {"status": "ready"}


SQL = text("""
WITH first_run AS (SELECT job_id,min(started_at) AS claimed FROM attempts GROUP BY job_id),
summary AS (
SELECT count(*) AS jobs,
count(*) FILTER(WHERE status='QUEUED') AS queued,
count(*) FILTER(WHERE status='PROCESSING') AS processing,
count(*) FILTER(WHERE status='RETRY_WAIT') AS delayed,
count(*) FILTER(WHERE status='COMPLETED') AS completed,
count(*) FILTER(WHERE status='FAILED') AS failed,
count(*) FILTER(WHERE status='CANCELLED') AS cancelled,
count(*) FILTER(WHERE status='COMPLETED' AND completed_at >= timezone('UTC',now())-interval '1 minute') AS completions_last_minute,
coalesce(avg(extract(epoch FROM claimed-created_at)),0)::float AS mean_wait_seconds
FROM jobs LEFT JOIN first_run ON jobs.id=first_run.job_id)
SELECT summary.*,
(SELECT count(*) FROM workers WHERE status IN ('IDLE','BUSY') AND
last_heartbeat >= timezone('UTC',now())-make_interval(secs=>:lease)) AS active_workers,
(SELECT count(*) FROM outbox WHERE state='PENDING') AS pending_events,
(SELECT count(*) FROM attempts WHERE delay IS NOT NULL) AS retries,
(SELECT count(*) FROM attempts WHERE reason='Execution lease expired') AS recoveries,
(SELECT count(*) FROM attempts WHERE outcome IN ('TRANSIENT','PERMANENT','EXHAUSTED')) AS failed_attempts,
(SELECT coalesce(avg(extract(epoch FROM finished_at-started_at)),0)::float FROM attempts) AS mean_attempt_seconds
FROM summary
""")


async def snapshot():
    async with engine.connect() as conn:
        data = dict(
            (await conn.execute(SQL, {"lease": get_settings().lease_seconds}))
            .mappings()
            .one()
        )
    terminal = data["completed"] + data["failed"]
    total = sum(counts.values())
    data.update(
        success_ratio=data["completed"] / max(terminal, 1),
        failure_ratio=data["failed"] / max(terminal, 1),
        api_requests=total,
        api_errors=counts["5xx"],
        api_error_ratio=counts["5xx"] / max(total, 1),
        api_mean_seconds=elapsed / max(total, 1),
    )
    return data


@router.get("/ops", include_in_schema=False)
async def dashboard():
    return FileResponse(
        Path(__file__).with_name("ops.html"),
        headers={
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
        },
    )


@router.get("/ops/data", dependencies=[Depends(authorize)])
async def data():
    return JSONResponse(await snapshot(), headers={"Cache-Control": "no-store"})


@router.get("/metrics", dependencies=[Depends(authorize)])
async def metrics():
    values = await snapshot()

    class Snapshot:
        def collect(self):
            for key, value in values.items():
                yield GaugeMetricFamily(
                    "fileflow_" + key, key.replace("_", " "), value=value
                )

    gauges = CollectorRegistry()
    gauges.register(Snapshot())
    return Response(
        generate_latest(registry) + generate_latest(gauges),
        media_type="text/plain; version=0.0.4",
        headers={"Cache-Control": "no-store"},
    )
