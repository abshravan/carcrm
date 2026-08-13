"""Dependency-injection providers.

Every collaborator an endpoint needs — settings, a session, a service — is
resolved here. Tests swap any of them with ``app.dependency_overrides``, which
is only possible because nothing is imported directly by the routers.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.database.session import Database
from backend.services.health import HealthService


def get_app_settings(request: Request) -> Settings:
    """Return the settings the running application was built with.

    Read from ``app.state`` rather than the module-level singleton so that an
    app constructed via ``create_app(custom_settings)`` — as tests do — is
    genuinely driven by those settings all the way down to the services.
    """
    settings: Settings = request.app.state.settings
    return settings


def get_database(request: Request) -> Database:
    """Return the :class:`Database` created during application startup."""
    database: Database = request.app.state.database
    return database


async def get_session(
    database: Annotated[Database, Depends(get_database)],
) -> AsyncIterator[AsyncSession]:
    """Yield a request-scoped session."""
    async for session in database.session():
        yield session


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_health_service(settings: SettingsDep) -> HealthService:
    """Construct the health service for the current request."""
    return HealthService(settings)


HealthServiceDep = Annotated[HealthService, Depends(get_health_service)]
