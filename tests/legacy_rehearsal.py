"""Simulate observed legacy drift in a new loopback database with synthetic jobs."""

import asyncio
import os
import runpy
import uuid

import asyncpg
from alembic import command
from alembic.config import Config

from tests.local import isolate

NULLABLE = {
    "users": "created_at",
    "workers": "status last_heartbeat created_at",
    "files": "created_at updated_at deleted",
    "jobs": "priority status progress retry_count max_retries created_at updated_at",
    "results": "type created_at",
}
REFERENCES = [
    ("files", "user_id", "users"),
    ("jobs", "user_id", "users"),
    ("jobs", "file_id", "files"),
    ("results", "job_id", "jobs"),
]


async def prepare():
    isolate()
    name = "ff" + uuid.uuid4().hex[:16]
    dsn = os.environ["DATABASE_URL"]
    local = dsn.replace("+asyncpg", "")
    assert local.startswith("postgresql://fileflow:localtest@127.0.0.1:55439/")
    root = await asyncpg.connect(local)
    try:
        await root.execute(f"CREATE DATABASE {name}")
    finally:
        await root.close()
    os.environ["DATABASE_URL"] = dsn.rsplit("/", 1)[0] + "/" + name
    db = await asyncpg.connect(local.rsplit("/", 1)[0] + "/" + name)
    try:
        async with db.transaction():
            for ddl in runpy.run_path("backend/migrations/versions/001_base.py")["ddl"]:
                if "INDEX ix_jobs_priority ON" not in ddl:
                    await db.execute(ddl.replace(" ON DELETE CASCADE", ""))
            for table, names in NULLABLE.items():
                for column in names.split():
                    await db.execute(
                        f"ALTER TABLE {table} ALTER COLUMN {column} DROP NOT NULL"
                    )
            await db.execute("""INSERT INTO users(email,password_hash,created_at) VALUES ('demo@example.invalid','unused',now());
            INSERT INTO files(user_id,original_name,storage_key,created_at,updated_at,deleted) VALUES (1,'fixture.png','fixture',now(),now(),false);
            INSERT INTO jobs(user_id,file_id,operations,priority,status,progress,retry_count,max_retries,created_at,updated_at)
            SELECT 1,1,'["resize"]','NORMAL',case when i<=10 then 'QUEUED' else 'PROCESSING' end,0,0,3,now(),now() FROM generate_series(1,15) i;""")
        async with db.transaction():
            # Only synthetic tables and fixture constraint names are modified here.
            for table, names in NULLABLE.items():
                for column in names.split():
                    await db.execute(
                        f"ALTER TABLE {table} ALTER COLUMN {column} SET NOT NULL"
                    )
            for table, column, parent in REFERENCES:
                await db.execute(
                    f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_fkey, ADD FOREIGN KEY ({column}) REFERENCES {parent}(id) ON DELETE CASCADE"
                )
            await db.execute("CREATE INDEX ix_jobs_priority ON jobs(priority)")
    finally:
        await db.close()


async def check():
    db = await asyncpg.connect(os.environ["DATABASE_URL"].replace("+asyncpg", ""))
    try:
        assert (
            await db.fetchval("select count(*) from jobs where status='QUEUED'") == 15
        )
        assert (
            await db.fetchval(
                "select count(distinct job_id) from outbox where state='PENDING'"
            )
            == 15
        )
        assert await db.fetchval("select count(*) from job_history") == 20
        print(
            "Local legacy rehearsal passed: 15 queued, 15 jobs pending publication, 20 history records"
        )
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(prepare())
    config = Config("backend/alembic.ini")
    command.upgrade(config, "head")
    command.check(config)
    asyncio.run(check())
