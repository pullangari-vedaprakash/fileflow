import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILES = [
    Path(__file__).resolve().parent / ".env",
    Path(__file__).resolve().parent.parent / ".env",
]

_DEFAULT_JWT_SECRET = "your-super-secret-jwt-key-change-in-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=None
        if os.getenv("FILEFLOW_TEST") == "1"
        else [str(p) for p in ENV_FILES if p.exists()],
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "FileFlow"
    monitor_token: str = Field("", repr=False)
    debug: bool = False
    idle_poll_seconds: float = Field(0.25, ge=0.1, le=60)
    coordinator_seconds: float = Field(0.5, ge=0.1, le=60)
    managed_worker_enabled: bool = False
    worker_concurrency: int = Field(2, ge=1, le=8)
    lease_seconds: int = Field(30, ge=3, le=600)
    max_attempts: int = Field(3, ge=1, le=10)
    retry_base: float = Field(2, ge=0.05, le=3600)
    retry_cap: float = Field(120, ge=0.1, le=86400)
    aging_rate: float = Field(1, ge=0.01, le=100)
    pending_limit: int = Field(20, ge=1)
    queue_capacity: int = Field(500, ge=1, le=10000)
    rate_per_minute: int = Field(180, ge=1)
    auth_per_minute: int = Field(30, ge=1)
    cache_seconds: int = Field(30, ge=1, le=300)
    retention_seconds: int = Field(86400, ge=600)
    reconcile_seconds: int = Field(15, ge=1)
    max_file_mb: int = Field(50, ge=1, le=50)
    namespace: str = Field("fileflow", pattern=r"^[A-Za-z0-9_-]{1,48}$")
    cleanup_enabled: bool = False

    database_url: str = (
        "postgresql+asyncpg://fileflow:fileflow123@localhost:5432/fileflow"
    )
    redis_url: str = "redis://localhost:6379/0"

    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin123"
    minio_bucket: str = "fileflow"
    minio_secure: bool = False

    jwt_secret: str = _DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 15
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    minio_public_endpoint: str = ""
    processing_timeout: int = Field(90, ge=1, le=1800)
    refresh_days: int = 7
    cookie_samesite: str = "lax"

    def model_post_init(self, context, /):
        if (
            self.cookie_samesite not in {"lax", "strict", "none"}
            or self.processing_timeout < 1
            or self.refresh_days < 1
            or self.jwt_expire_minutes < 1
        ):
            raise ValueError("Check session and timeout settings")
        if self.jwt_algorithm != "HS256" or "*" in self.cors_origins:
            raise ValueError("Use HS256 and explicit origins")
        url = self.database_url
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        if "sslmode=require" in url:
            url = url.replace("sslmode=require", "ssl=require")
        self.database_url = url

        # --- Production safety checks ---
        if self.monitor_token and (
            len(self.monitor_token) < 32
            or self.monitor_token == self.jwt_secret
            or not self.monitor_token.isascii()
            or not self.monitor_token.isprintable()
        ):
            raise ValueError("Use a distinct random operator token")
        if not self.debug:
            tls = parse_qs(urlsplit(self.database_url).query).get("ssl", [])
            if (
                len(self.jwt_secret.encode()) < 32
                or self.jwt_secret == _DEFAULT_JWT_SECRET
            ):
                raise ValueError(
                    "FATAL: JWT_SECRET is the default or shorter than 32 bytes. "
                    "Set JWT_SECRET to a strong random secret via environment "
                    "variable before running in production (DEBUG=False)."
                )
            if (
                not self.minio_secure
                or not self.redis_url.startswith("rediss://")
                or tls not in (["require"], ["verify-full"])
                or any(
                    not origin.startswith("https://")
                    or not urlsplit(origin).hostname
                    or urlsplit(origin).netloc != origin[8:]
                    or "@" in origin
                    for origin in self.cors_origins.split(",")
                )
            ):
                raise ValueError(
                    "Production requires encrypted storage, Redis, database and HTTPS origins"
                )


@lru_cache
def get_settings() -> Settings:
    return Settings()
