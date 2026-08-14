"""Dependency-injection providers.

Every collaborator an endpoint needs — settings, a session, a service — is
resolved here. Tests swap any of them with ``app.dependency_overrides``, which
is only possible because nothing is imported directly by the routers.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.exceptions import PermissionDeniedError
from backend.database.session import Database
from backend.models.kiosk_device import KioskDevice
from backend.models.user import User, UserRole
from backend.repositories.customer import CustomerRepository
from backend.repositories.job import JobRepository
from backend.repositories.job_assignment import JobAssignmentRepository
from backend.repositories.job_status_event import JobStatusEventRepository
from backend.repositories.kiosk_device import KioskDeviceRepository
from backend.repositories.refresh_token import RefreshTokenRepository
from backend.repositories.user import UserRepository
from backend.repositories.vehicle import VehicleRepository
from backend.services.auth import AuthenticationError, AuthService
from backend.services.customer import CustomerService
from backend.services.health import HealthService
from backend.services.job import JobService
from backend.services.kiosk import DeviceNotAuthorisedError, KioskService
from backend.services.vehicle import VehicleService

logger = logging.getLogger(__name__)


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


# --- Authentication ------------------------------------------------------

# auto_error=False so a missing header produces our own error envelope rather
# than Starlette's, keeping every 401 the same shape.
_bearer_scheme = HTTPBearer(auto_error=False, description="Access token from /auth/login")


def get_auth_service(session: SessionDep, settings: SettingsDep) -> AuthService:
    """Construct the auth service with its repositories for this request."""
    return AuthService(
        users=UserRepository(session),
        refresh_tokens=RefreshTokenRepository(session),
        settings=settings,
    )


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


async def get_current_user(
    auth: AuthServiceDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
) -> User:
    """Resolve the authenticated user from the ``Authorization`` header.

    Raises:
        AuthenticationError: If the header is missing, malformed, or the token
            is invalid.
    """
    if credentials is None or not credentials.credentials:
        msg = "Not authenticated"
        raise AuthenticationError(msg)
    return await auth.user_from_access_token(credentials.credentials)


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*allowed: UserRole) -> Callable[[User], User]:
    """Build a dependency that admits only the listed roles.

    Used as ``Depends(require_roles(UserRole.OWNER))``. Authorisation is
    declared on the route rather than checked inside handlers, so a route
    without a guard is visibly unguarded during review.
    """
    allowed_set = frozenset(allowed)

    def guard(user: CurrentUser) -> User:
        """Return the user when their role is permitted, else raise."""
        if user.role not in allowed_set:
            logger.info(
                "Denied by role guard",
                extra={
                    "user_id": str(user.id),
                    "role": user.role.value,
                    "required": sorted(role.value for role in allowed_set),
                },
            )
            msg = "Your role does not permit this action"
            raise PermissionDeniedError(
                msg, details={"required_roles": sorted(role.value for role in allowed_set)}
            )
        return user

    return guard


# Named guards, so a route's authorisation reads as part of its signature and
# the same role set is never spelled out twice.
OwnerOnly = Annotated[User, Depends(require_roles(UserRole.OWNER))]
ReceptionOrAbove = Annotated[
    User, Depends(require_roles(UserRole.RECEPTION, UserRole.ADVISOR, UserRole.OWNER))
]
# Deciding who works on what is the advisor's job, not reception's. Reception
# takes a vehicle in; distributing the work across the workshop is a different
# decision, made by somebody who knows what is on each bench.
AdvisorOrAbove = Annotated[User, Depends(require_roles(UserRole.ADVISOR, UserRole.OWNER))]


def get_customer_service(session: SessionDep, settings: SettingsDep) -> CustomerService:
    """Construct the customer service with its repository for this request."""
    return CustomerService(customers=CustomerRepository(session), settings=settings)


CustomerServiceDep = Annotated[CustomerService, Depends(get_customer_service)]


def get_vehicle_service(session: SessionDep, settings: SettingsDep) -> VehicleService:
    """Construct the vehicle service with its repositories for this request."""
    return VehicleService(
        vehicles=VehicleRepository(session),
        customers=CustomerRepository(session),
        settings=settings,
    )


VehicleServiceDep = Annotated[VehicleService, Depends(get_vehicle_service)]


def get_job_service(session: SessionDep, settings: SettingsDep) -> JobService:
    """Construct the job service with its repositories for this request."""
    return JobService(
        jobs=JobRepository(session),
        customers=CustomerRepository(session),
        vehicles=VehicleRepository(session),
        assignments=JobAssignmentRepository(session),
        events=JobStatusEventRepository(session),
        users=UserRepository(session),
        settings=settings,
    )


JobServiceDep = Annotated[JobService, Depends(get_job_service)]


# --- Kiosk ---------------------------------------------------------------

# A terminal presents a long-lived device token, not a user's bearer token.
# auto_error=False so a missing header produces our own error envelope.
_kiosk_scheme = APIKeyHeader(
    name="X-Kiosk-Token",
    auto_error=False,
    description="Token issued when the terminal was enrolled",
)


def get_kiosk_service(session: SessionDep, settings: SettingsDep) -> KioskService:
    """Construct the kiosk service for this request.

    It composes the customer and vehicle services rather than their
    repositories, so the kiosk cannot become a second, laxer path into the
    same data.
    """
    return KioskService(
        devices=KioskDeviceRepository(session),
        customers=get_customer_service(session, settings),
        vehicles=get_vehicle_service(session, settings),
        jobs=get_job_service(session, settings),
        settings=settings,
    )


KioskServiceDep = Annotated[KioskService, Depends(get_kiosk_service)]


async def get_current_kiosk(
    service: KioskServiceDep,
    token: Annotated[str | None, Depends(_kiosk_scheme)],
) -> KioskDevice:
    """Resolve the terminal from its ``X-Kiosk-Token`` header.

    Raises:
        DeviceNotAuthorisedError: If the header is missing, unrecognised, or
            the device has been revoked.
    """
    if not token:
        msg = "This terminal is not authorised"
        raise DeviceNotAuthorisedError(msg)
    return await service.authenticate_device(token)


CurrentKiosk = Annotated[KioskDevice, Depends(get_current_kiosk)]
