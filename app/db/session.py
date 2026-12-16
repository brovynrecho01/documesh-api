"""Async SQLAlchemy engine and session factory optimized for local & Vercel Serverless."""

from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings


def build_async_engine(settings: Settings) -> AsyncEngine:
    """Create an AsyncEngine using NullPool in production and standard pooling locally."""
    engine_kwargs: dict[str, Any] = {
        "echo": False,
        "future": True,
    }

    connect_args = settings.get_asyncpg_connect_args()
    if connect_args:
        engine_kwargs["connect_args"] = connect_args

    if settings.is_production:
        engine_kwargs["poolclass"] = NullPool
    else:
        engine_kwargs["pool_size"] = 5
        engine_kwargs["max_overflow"] = 10
        engine_kwargs["pool_pre_ping"] = True

    return create_async_engine(settings.async_database_url, **engine_kwargs)


engine: AsyncEngine = build_async_engine(get_settings())

AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session per request."""
    async with AsyncSessionLocal() as session:
        yield session
