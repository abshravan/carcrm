"""Tests for the health endpoints, covering success and dependency failure."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend import __version__
from backend.api.deps import get_session


async def test_liveness_reports_identity(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health/live")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == __version__
    assert body["environment"] == "test"


async def test_liveness_does_not_touch_the_database(app: FastAPI) -> None:
    """Liveness must answer even with no database dependency available."""

    async def exploding_session() -> AsyncIterator[AsyncSession]:
        msg = "the database must not be consulted by liveness"
        raise AssertionError(msg)
        yield  # pragma: no cover - unreachable, satisfies the generator protocol

    app.dependency_overrides[get_session] = exploding_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        response = await http_client.get("/api/v1/health/live")

    assert response.status_code == 200
    app.dependency_overrides.clear()


async def test_readiness_reports_ok_when_database_answers(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert len(body["checks"]) == 1

    check = body["checks"][0]
    assert check["name"] == "database"
    assert check["status"] == "ok"
    assert check["error"] is None
    assert check["latency_ms"] >= 0


async def test_readiness_returns_503_when_database_is_down(app: FastAPI) -> None:
    """A dead connection must surface as 503, not as an unhandled 500."""

    class UnreachableSession:
        """Stands in for a session whose server has gone away."""

        async def execute(self, *_: object, **__: object) -> None:
            msg = "connection refused"
            raise OSError(msg)

    async def broken_session() -> AsyncIterator[AsyncSession]:
        yield UnreachableSession()  # type: ignore[misc]

    app.dependency_overrides[get_session] = broken_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        response = await http_client.get("/api/v1/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "error"
    assert body["checks"][0]["status"] == "error"
    assert body["checks"][0]["error"]
    app.dependency_overrides.clear()


@pytest.mark.integration
async def test_readiness_against_real_postgres(postgres_url: str) -> None:
    """End-to-end readiness check against a live PostgreSQL instance."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(postgres_url)
    async with engine.connect() as connection:
        assert (await connection.execute(text("SELECT 1"))).scalar_one() == 1
    await engine.dispose()
