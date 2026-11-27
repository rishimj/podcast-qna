"""Shared Postgres fixtures. Tests that need a database run against TEST_DATABASE_URL.

Locally that is the compose Postgres (deploy/compose.yaml); CI runs a service container.
When it is unreachable these tests are skipped, never pointed at another database.
"""

import os

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL", "postgresql+asyncpg://podcast:podcast-dev@127.0.0.1:5433/podcast_test"
)


@pytest.fixture
async def pg_sessions():
    from db.models import Base

    engine = create_async_engine(TEST_DATABASE_URL)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except OSError as exc:
        await engine.dispose()
        pytest.skip(f"Postgres not reachable at TEST_DATABASE_URL ({exc})")
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()
