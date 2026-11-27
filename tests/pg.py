"""Shared Postgres fixtures. Tests that need a database run against PODCAST_TEST_DATABASE_URL.

Locally that is the compose Postgres (deploy/compose.yaml); CI runs a service container.
When it is unreachable these tests are skipped, never pointed at another database.
"""

import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

TEST_DATABASE_URL = os.getenv(
    "PODCAST_TEST_DATABASE_URL", "postgresql+asyncpg://podcast:podcast-dev@127.0.0.1:5433/podcast_test"
)


@pytest.fixture
async def pg_sessions():
    from db.models import Base

    engine = create_async_engine(TEST_DATABASE_URL)
    try:
        async with engine.begin() as conn:
            # Start from an empty schema, so tables left by older models can't interfere.
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
            await conn.run_sync(Base.metadata.create_all)
    except OSError as exc:
        await engine.dispose()
        pytest.skip(f"Postgres not reachable at PODCAST_TEST_DATABASE_URL ({exc})")
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()
