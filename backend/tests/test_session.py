"""Tests for the request-scoped unit of work.

These run against real PostgreSQL because the behaviour under test — commit on
success, rollback on failure — is the transaction semantics of the actual
driver, and verifying it against SQLite would prove nothing about production.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text

from backend.core.config import Settings
from backend.database.session import Database

pytestmark = pytest.mark.integration


@pytest.fixture
async def database(postgres_url: str) -> AsyncIterator[Database]:
    """Yield a :class:`Database` pointed at the integration database."""
    db = Database(
        Settings(
            database_url=postgres_url,
            environment="test",
            jwt_secret_key="integration-test-signing-key-long-enough",
        )
    )
    async with db.engine.begin() as connection:
        await connection.execute(text("DROP TABLE IF EXISTS session_probe"))
        await connection.execute(text("CREATE TABLE session_probe (value TEXT NOT NULL)"))

    yield db

    async with db.engine.begin() as connection:
        await connection.execute(text("DROP TABLE IF EXISTS session_probe"))
    await db.dispose()


async def _count(database: Database) -> int:
    async with database.engine.connect() as connection:
        result = await connection.execute(text("SELECT count(*) FROM session_probe"))
        return int(result.scalar_one())


async def test_session_commits_when_the_request_succeeds(database: Database) -> None:
    async for session in database.session():
        await session.execute(text("INSERT INTO session_probe (value) VALUES ('kept')"))

    assert await _count(database) == 1


async def test_session_rolls_back_when_the_request_raises(database: Database) -> None:
    """A failure anywhere in the request must leave no partial writes behind."""
    with pytest.raises(RuntimeError, match="handler blew up"):
        async for session in database.session():
            await session.execute(text("INSERT INTO session_probe (value) VALUES ('discarded')"))
            msg = "handler blew up"
            raise RuntimeError(msg)

    assert await _count(database) == 0


async def test_dispose_closes_the_pool(postgres_url: str) -> None:
    db = Database(
        Settings(
            database_url=postgres_url,
            environment="test",
            jwt_secret_key="integration-test-signing-key-long-enough",
        )
    )
    async with db.engine.connect() as connection:
        assert (await connection.execute(text("SELECT 1"))).scalar_one() == 1

    await db.dispose()

    # Disposing is idempotent; shutdown must not fail if called twice.
    await db.dispose()
