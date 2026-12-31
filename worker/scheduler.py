"""Shared indexes and delayed promotion. All replicas can run the same coordination loop."""

import asyncio
import time

from cleanup import cleanup
from config import get_settings
from delivery import dispatch, promote, reconcile
from recovery import recover
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError
from telemetry import event


async def coordinate(client, stop):
    settings = get_settings()
    next_repair = next_cleanup = 0
    while not stop.is_set():
        try:
            await recover()
            await dispatch(client)
            if time.monotonic() >= next_repair:
                await reconcile(client)
                next_repair = time.monotonic() + settings.reconcile_seconds
            await promote(client)
            if settings.cleanup_enabled and time.monotonic() >= next_cleanup:
                next_cleanup = time.monotonic() + 60
                await cleanup()
        except (RedisError, SQLAlchemyError, OSError, TimeoutError) as exc:
            event("coordinator_retry", error=type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), settings.coordinator_seconds)
        except TimeoutError:
            pass
