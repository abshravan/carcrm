"""Health-check business logic.

Deliberately free of FastAPI imports. The router decides the HTTP status code;
this service only reports facts about the system.
"""

from __future__ import annotations

import logging
import time

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend import __version__
from backend.core.config import Settings
from backend.schemas.health import DependencyCheck, LivenessResponse, ReadinessResponse

logger = logging.getLogger(__name__)


class HealthService:
    """Answers "is the process up?" and "can it serve traffic?"."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def liveness(self) -> LivenessResponse:
        """Return process identity. Never touches a dependency.

        A liveness probe that checked the database would have the orchestrator
        restart a healthy API every time PostgreSQL hiccuped.
        """
        return LivenessResponse(
            app=self._settings.app_name,
            version=__version__,
            environment=self._settings.environment,
        )

    async def readiness(self, session: AsyncSession) -> ReadinessResponse:
        """Verify every dependency required to serve a request."""
        checks = [await self._check_database(session)]
        overall = "ok" if all(check.status == "ok" for check in checks) else "error"
        return ReadinessResponse(status=overall, checks=checks)

    async def _check_database(self, session: AsyncSession) -> DependencyCheck:
        """Round-trip a trivial query to prove the connection pool works."""
        started = time.perf_counter()
        try:
            await session.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001 - any failure means "not ready"
            elapsed_ms = (time.perf_counter() - started) * 1000
            logger.warning("Database readiness check failed: %s", exc)
            return DependencyCheck(
                name="database",
                status="error",
                latency_ms=round(elapsed_ms, 2),
                error=str(exc),
            )

        elapsed_ms = (time.perf_counter() - started) * 1000
        return DependencyCheck(name="database", status="ok", latency_ms=round(elapsed_ms, 2))
