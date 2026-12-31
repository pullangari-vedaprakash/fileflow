import os
import ssl

from config import get_settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

settings = get_settings()


# Neon URLs include sslmode / channel_binding that asyncpg rejects.
# Strip them and pass SSL through connect_args instead.
def connection_settings(url):
    if "ssl=" in url or "sslmode=" in url or "neon.tech" in url:
        # Verify the certificate chain and hostname without requiring ~/.postgresql/root.crt.
        return url.partition("?")[0], {"ssl": ssl.create_default_context()}
    return url, {}


url, connect_args = connection_settings(settings.database_url)

engine = create_async_engine(
    url,
    echo=False,
    pool_pre_ping=True,
    connect_args=connect_args,
    hide_parameters=True,
    **({"poolclass": NullPool} if os.getenv("FILEFLOW_TEST") == "1" else {}),
)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db():
    async with async_session() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db():
    async with engine.connect() as conn:
        version = await conn.scalar(text("SELECT version_num FROM alembic_version"))
        if version != "003":
            raise RuntimeError("Run alembic upgrade head before starting FileFlow")
