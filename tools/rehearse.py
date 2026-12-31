"""Restore only to a new loopback PostgreSQL instance. Never execute production DDL."""

import asyncio
import json
import logging
import os
import secrets
import ssl
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg
from dotenv import dotenv_values
from minio import Minio
from minio.error import S3Error
from neon_backup import IMAGE, read_backup

logging.disable(logging.CRITICAL)
tables = ("users", "files", "jobs", "results", "workers")
required = {
    "users": "created_at",
    "workers": "status last_heartbeat created_at",
    "files": "created_at updated_at deleted",
    "jobs": "priority status progress retry_count max_retries created_at updated_at",
    "results": "type created_at",
}
refs = [
    ("files", "user_id", "users"),
    ("jobs", "user_id", "users"),
    ("jobs", "file_id", "files"),
    ("results", "job_id", "jobs"),
]


def verify(condition):
    if not condition:
        raise RuntimeError("verification failed")


def docker(*args, data=None, env=None):
    return (
        subprocess.run(
            ["docker", *args],
            input=data,
            env=env,
            capture_output=True,
            check=True,
            timeout=120,
        )
        .stdout.decode()
        .strip()
    )


async def snapshot(c):
    records = {}
    for t in tables:
        rows = await c.fetch(f"select to_jsonb(x)::text from public.{t} x order by id")
        records[t] = [json.loads(r[0]) for r in rows]
    return records


async def compare_source(local, settings):
    x = urlsplit(settings["DATABASE_URL"])
    verify(x.hostname.endswith(".neon.tech"))
    remote = await asyncpg.connect(
        x._replace(query="").geturl(), ssl=ssl.create_default_context(), timeout=20
    )
    try:
        async with remote.transaction(readonly=True, isolation="repeatable_read"):
            original = await snapshot(remote)
            verify(original == await snapshot(local))
            print("Exact source match", {t: len(rows) for t, rows in original.items()})
    finally:
        await remote.close()
    return original


async def normalize(c):
    for t, names in required.items():
        for name in names.split():
            await c.execute(f"alter table {t} alter column {name} set not null")
    for t, col, parent in refs:
        constraints = await c.fetch(
            """select conname from pg_constraint where conrelid=$1::regclass and confrelid=$2::regclass and contype='f' and conkey=array[(select attnum from pg_attribute where attrelid=$1::regclass and attname=$3)]""",
            t,
            parent,
            col,
        )
        verify(len(constraints) == 1)
        fk = constraints[0][0].replace('"', '""')
        await c.execute(
            f'alter table {t} drop constraint "{fk}", add constraint "{fk}" foreign key ({col}) references {parent}(id) on delete cascade'
        )
    for t in ("jobs", "files"):
        idx = f"ix_{t}_user_created"
        definition = await c.fetchval(
            "select indexdef from pg_indexes where schemaname='public' and indexname=$1",
            idx,
        )
        print(idx, "descending", "DESC" in definition)
        verify("UNIQUE" not in definition)
        await c.execute(f"drop index {idx}")
        await c.execute(f"create index {idx} on {t}(user_id,created_at)")
    await c.execute("create index ix_jobs_priority on jobs(priority)")


async def classify(c, settings):
    host = settings["MINIO_ENDPOINT"]
    verify(host.endswith(".r2.cloudflarestorage.com"))
    s = Minio(
        host,
        settings["MINIO_ACCESS_KEY"],
        settings["MINIO_SECRET_KEY"],
        secure=True,
        region="auto",
    )
    jobs = await c.fetch(
        """select j.id,j.status,f.storage_key,f.size,f.deleted,j.user_id=f.user_id as owned,exists(select from results r where r.job_id=j.id) as published from jobs j join files f on f.id=j.file_id where j.status in ('QUEUED','PROCESSING','RETRY_WAIT') order by j.id"""
    )
    verify(len(jobs) == 15)
    missing = []
    keep = []
    for j in jobs:
        verify(j["owned"] and not j["deleted"] and not j["published"])
        try:
            stat = s.stat_object(settings["MINIO_BUCKET"], j["storage_key"])
        except S3Error as e:
            if e.code != "NoSuchKey":
                raise
            missing.append(j["id"])
        else:
            verify(stat.size == j["size"] and j["status"] == "QUEUED")
            keep.append(j["id"])
    verify(len(missing) == 12 and len(keep) == 3)
    print("Missing IDs", missing, "queue IDs", keep)
    return missing, keep


async def run(cid, url, password, archive):
    conn = await asyncpg.connect(url)
    try:
        before = await compare_source(conn, dotenv_values(".env"))
        missing, keep = await classify(conn, dotenv_values(".env"))
        txn = conn.transaction()
        await txn.start()
        await normalize(conn)
        await txn.rollback()
        verify(await snapshot(conn) == before)
        print("Normalization rollback passed")
        async with conn.transaction():
            await normalize(conn)
        env = dict(
            os.environ,
            FILEFLOW_TEST="1",
            DEBUG="true",
            DATABASE_URL=url.replace("postgresql:", "postgresql+asyncpg:"),
            JWT_SECRET=secrets.token_hex(32),
            REDIS_URL="redis://127.0.0.1:1",
            MINIO_ENDPOINT="127.0.0.1:1",
        )

        def migrate(*args):
            result = subprocess.run(
                [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", *args],
                env=env,
                capture_output=True,
                timeout=90,
                check=False,
            )
            if result.returncode:
                import re

                print(
                    re.findall(
                        r"Index\('([a-zA-Z0-9_]+)'", str(result.stdout + result.stderr)
                    )
                )
                print(
                    "Alembic error",
                    args,
                    [
                        x
                        for x in [
                            "remove_index",
                            "add_index",
                            "remove_constraint",
                            "modify_type",
                            "add_constraint",
                            "modify_nullable",
                            "ERROR",
                            "KeyError",
                        ]
                        if x in str(result.stdout + result.stderr)
                    ],
                )
                raise RuntimeError

        migrate("upgrade", "002")

        async def disposition():
            rows = await conn.fetch(
                """update jobs set status='FAILED',error_message='INPUT_NOT_FOUND',completed_at=timezone('UTC',now()),updated_at=timezone('UTC',now()) where id=any($1::int[]) and status in ('QUEUED','PROCESSING') returning id""",
                missing,
            )
            verify(len(rows) == 12)

        txn = conn.transaction()
        await txn.start()
        await disposition()
        await txn.rollback()
        verify(
            await conn.fetchval("select count(*) from job_history")
            == len(before["jobs"])
        )
        async with conn.transaction():
            await disposition()
        migrate("upgrade", "003")
        migrate("check")
        after = await snapshot(conn)
        for t in tables:
            verify(len(before[t]) == len(after[t]))
            for a, b in zip(before[t], after[t], strict=True):
                ignore = (
                    {"status", "error_message", "completed_at", "updated_at"}
                    if t == "jobs" and a["id"] in missing
                    else set()
                )
                verify(all(b[k] == v for k, v in a.items() if k not in ignore))
        verify(
            await conn.fetchval(
                "select count(*) from jobs where id=any($1) and status='FAILED' and error_message='INPUT_NOT_FOUND'",
                missing,
            )
            == 12
        )
        verify(
            await conn.fetchval(
                "select count(*) from job_history where job_id=any($1) and status='FAILED' and reason='INPUT_NOT_FOUND'",
                missing,
            )
            == 12
        )
        verify(
            await conn.fetchval("select count(*) from job_history")
            == len(before["jobs"]) + 12
        )
        verify(
            await conn.fetchval("select array_agg(job_id order by job_id) from outbox")
            == keep
        )
        verify(await conn.fetchval("select count(*) from attempts") == 0)
        print(
            "003 drift check, preservation, 12 audited failures, 3 queued, zero attempts passed"
        )
        docker("exec", cid, "createdb", "-U", "postgres", "recovered")
        restore(cid, "recovered", archive)
        recovery = await asyncpg.connect(url.rsplit("/", 1)[0] + "/recovered")
        try:
            verify(await snapshot(recovery) == before)
            verify(
                await recovery.fetchval(
                    "select to_regclass('public.alembic_version') is null"
                )
            )
            print("Independent full restore and original row comparison passed")
        finally:
            await recovery.close()
    finally:
        await conn.close()


def restore(cid, name, archive):
    docker(
        "exec",
        "-i",
        cid,
        "pg_restore",
        "--no-owner",
        "--no-privileges",
        "--single-transaction",
        "-U",
        "postgres",
        "-d",
        name,
        data=archive,
    )


def main():
    archive = read_backup(sys.argv[1])
    pw = secrets.token_hex(24)
    cid = docker(
        "run",
        "--rm",
        "-d",
        "--log-driver=none",
        "--tmpfs",
        "/var/lib/postgresql:rw,size=512m",
        "-p",
        "127.0.0.1::5432",
        "-e",
        "POSTGRES_PASSWORD",
        IMAGE,
        env=dict(os.environ, POSTGRES_PASSWORD=pw),
    )
    try:
        port = int(docker("port", cid, "5432/tcp").split(":")[-1])
        for _ in range(40):
            try:
                docker("exec", cid, "pg_isready", "-h", "127.0.0.1", "-U", "postgres")
                break
            except subprocess.CalledProcessError:
                time.sleep(0.5)
        restore(cid, "postgres", archive)
        print("Restored local archive")
        asyncio.run(
            run(
                cid,
                f"postgresql://postgres:{pw}@127.0.0.1:{port}/postgres",
                pw,
                archive,
            )
        )
    finally:
        docker("stop", cid)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        import traceback

        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)
                if t.filename.endswith("rehearse.py")
            ],
        )
        if isinstance(exc, subprocess.CalledProcessError):
            print(
                [
                    k
                    for k in (
                        "role",
                        "permission",
                        "extension",
                        "already exists",
                        "syntax",
                        "not exist",
                        "timeout",
                        "unrecognized",
                    )
                    if k in str(exc.stderr)
                ]
            )
        sys.exit(1)
