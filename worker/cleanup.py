import asyncio
import logging
from datetime import timedelta

from config import get_settings
from database import async_session
from delivery import clock
from minio.error import MinioException
from models import Attempt, Garbage
from sqlalchemy import select
from storage import storage
from urllib3.exceptions import HTTPError


def purge_attempt(prefix):
    for obj in storage.client.list_objects(
        storage.bucket, prefix=prefix, recursive=True
    ):
        storage.delete_file(obj.object_name)


async def cleanup():
    # Only failed, fenced attempts can be reclaimed. Successful outputs stay owned.
    cutoff = clock - timedelta(
        seconds=max(
            get_settings().retention_seconds, get_settings().processing_timeout + 60
        )
    )
    async with async_session.begin() as db:
        for model, conditions in [
            (
                Attempt,
                (
                    Attempt.finished_at < cutoff,
                    Attempt.outcome != "COMPLETED",
                    Attempt.cleaned.is_(False),
                ),
            ),
            (Garbage, (Garbage.due <= clock,)),
        ]:
            rows = await db.scalars(
                select(model)
                .where(*conditions)
                .limit(20)
                .with_for_update(skip_locked=True)
            )
            for row in rows:
                try:
                    if model is Attempt:
                        await asyncio.to_thread(
                            purge_attempt, f"results/{row.job_id}/{row.id}/"
                        )
                        row.cleaned = True
                    else:
                        await asyncio.to_thread(storage.delete_file, row.key)
                        await db.delete(row)
                except (MinioException, HTTPError, OSError):
                    logging.getLogger(__name__).warning("Object cleanup deferred")
