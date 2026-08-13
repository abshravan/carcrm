"""Shared pytest fixtures.

Unit tests run against in-memory SQLite so the suite needs no services. Tests
that genuinely need PostgreSQL are marked ``integration`` and skip when
``CARCRM_TEST_DATABASE_URL`` is unset.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.api.deps import get_session
from backend.core.config import Settings
from backend.database.base import Base
from backend.main import create_app

SQLITE_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture
def settings() -> Settings:
    """Return settings suitable for tests, independent of the ambient env."""
    return Settings(
        environment="test",
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        log_level="WARNING",
    )


@pytest.fixture
async def sqlite_session() -> AsyncIterator[AsyncSession]:
    """Yield a session backed by a fresh in-memory SQLite database.

    Every test gets its own engine, so schema and data never leak between them.
    """
    engine = create_async_engine(SQLITE_URL)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with factory() as session:
        yield session

    await engine.dispose()


@pytest.fixture
def app(settings: Settings) -> Iterator[FastAPI]:
    """Return an application instance without a live database engine.

    ``create_app`` is called directly rather than importing ``backend.main.app``
    so the test controls the settings. The lifespan is never entered, so no
    connection to PostgreSQL is attempted.
    """
    yield create_app(settings)


@pytest.fixture
async def client(app: FastAPI, sqlite_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """Return an HTTP client bound to the app, with the DB session overridden."""

    async def override_session() -> AsyncIterator[AsyncSession]:
        yield sqlite_session

    app.dependency_overrides[get_session] = override_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client
    app.dependency_overrides.clear()


@pytest.fixture
def postgres_url() -> str:
    """Return the integration-test DSN, skipping the test when it is unset."""
    url = os.getenv("CARCRM_TEST_DATABASE_URL")
    if not url:
        pytest.skip("CARCRM_TEST_DATABASE_URL is not set")
    return url
