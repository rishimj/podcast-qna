"""Async engine and session factory.

PODCAST_DATABASE_URL uses the asyncpg driver (named so it can't collide with the unused
DATABASE_URL placeholder in config.env), for example
postgresql+asyncpg://podcast:podcast-dev@127.0.0.1:5433/podcast
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

DEFAULT_DATABASE_URL = "postgresql+asyncpg://podcast:podcast-dev@127.0.0.1:5433/podcast"


def database_url() -> str:
    return os.getenv("PODCAST_DATABASE_URL", DEFAULT_DATABASE_URL)


def sync_database_url(url: str | None = None) -> str:
    """The same URL with the psycopg driver, for Alembic and one-off scripts."""
    return (url or database_url()).replace("+asyncpg", "+psycopg")


@lru_cache(maxsize=4)
def get_engine(url: str | None = None) -> AsyncEngine:
    return create_async_engine(url or database_url(), pool_pre_ping=True, pool_size=5)


@lru_cache(maxsize=4)
def get_sessionmaker(url: str | None = None) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(url), expire_on_commit=False)


@asynccontextmanager
async def session_scope(url: str | None = None) -> AsyncIterator[AsyncSession]:
    """A session that commits on success and rolls back on error."""
    async with get_sessionmaker(url)() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
