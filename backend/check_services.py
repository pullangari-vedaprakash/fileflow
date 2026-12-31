"""Read-only checks. Never print URLs or server error messages."""

import asyncio

import httpx
import redis.asyncio as redis
from database import engine, settings
from models import Base
from sqlalchemy import inspect
from storage import storage


async def check(name, call):
    try:
        print(name, await asyncio.wait_for(call(), 55))
    except Exception as exc:  # noqa: BLE001 - redact provider-specific failures at the diagnostic boundary
        cause = exc.__cause__ or exc.__context__
        print(
            name,
            type(exc).__name__,
            type(cause).__name__,
            getattr(cause, "errno", None),
        )


async def schema():
    async with engine.connect() as c:
        await c.exec_driver_sql("SET TRANSACTION READ ONLY")

        def compare(conn):
            db = inspect(conn)
            return {
                t.name: "missing"
                if not db.has_table(t.name)
                else sorted(
                    set(t.columns.keys())
                    - {col["name"] for col in db.get_columns(t.name)}
                )
                for t in Base.metadata.sorted_tables
            }

        return await c.run_sync(compare)


async def ping():
    if not settings.redis_url.startswith("rediss://"):
        return "TLS URL missing"
    async with redis.from_url(settings.redis_url) as client:
        return await client.ping()


async def main():
    async with httpx.AsyncClient(timeout=50) as client:

        async def status(url):
            return (await client.get(url)).status_code

        await asyncio.gather(
            check("DB missing columns", schema),
            check("Redis TLS", ping),
            check(
                "Storage HEAD",
                lambda: asyncio.to_thread(storage.client.bucket_exists, storage.bucket),
            ),
            check(
                "Render",
                lambda: status("https://fileflow-api-ldp8.onrender.com/health"),
            ),
            check("Vercel", lambda: status("https://fileflow-iota.vercel.app")),
        )
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
