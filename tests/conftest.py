import os
import sys

import pytest_asyncio

backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
worker_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "worker"))
for p in (backend_path, worker_path):
    if p not in sys.path:
        sys.path.insert(0, p)

from tests.sandbox import provision

provision(0)
from database import engine
from storage import storage


@pytest_asyncio.fixture(scope="session", autouse=True)
async def cleanup_engine():
    if not storage.client.bucket_exists(storage.bucket):
        storage.client.make_bucket(storage.bucket)
    yield
    from routers import jobs

    await jobs.redis_client.aclose()
    await engine.dispose()
