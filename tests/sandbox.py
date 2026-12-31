"""Each run gets a separate local database, Redis namespace and bucket."""

import asyncio
import os
import uuid

import asyncpg
from alembic import command
from alembic.config import Config

from tests.local import isolate


def provision(index, **options):
    isolate()
    name = "ff" + uuid.uuid4().hex[:16]

    async def create():
        conn = await asyncpg.connect(
            host="127.0.0.1",
            port=55439,
            user="fileflow",
            password="localtest",
            database="fileflow_test",
        )
        try:
            await conn.execute(f"CREATE DATABASE {name}")
        finally:
            await conn.close()

    asyncio.run(create())
    os.environ.update(
        DATABASE_URL=os.environ["DATABASE_URL"].rsplit("/", 1)[0] + "/" + name,
        REDIS_URL=f"redis://127.0.0.1:56389/{index}",
        NAMESPACE=name,
        MINIO_BUCKET=name,
    )
    os.environ.update(options)
    command.upgrade(Config("backend/alembic.ini"), "head")
    return name
