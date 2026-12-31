import os
import secrets


def isolate():
    os.environ.update(
        FILEFLOW_TEST="1",
        NAMESPACE="fftest",
        CLEANUP_ENABLED="true",
        AUTH_PER_MINUTE="500",
        RETRY_BASE="0.1",
        RECONCILE_SECONDS="2",
        DATABASE_URL="postgresql+asyncpg://fileflow:localtest@127.0.0.1:55439/fileflow_test",
        REDIS_URL="redis://127.0.0.1:56389/0",
        MINIO_ENDPOINT="127.0.0.1:55009",
        MINIO_SECURE="false",
        MINIO_ACCESS_KEY="testing",
        MINIO_SECRET_KEY="testing",
        MINIO_BUCKET="fileflow-test",
        MONITOR_TOKEN=secrets.token_hex(32),
        JWT_SECRET=secrets.token_hex(32),
        DEBUG="true",
        MINIO_PUBLIC_ENDPOINT="",
        CORS_ORIGINS="http://localhost:3000,http://127.0.0.1:3000",
    )
