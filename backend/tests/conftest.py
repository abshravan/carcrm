"""Shared pytest fixtures.

Unit tests run against in-memory SQLite so the suite needs no services. Tests
that genuinely need PostgreSQL are marked ``integration`` and skip when
``CARCRM_TEST_DATABASE_URL`` is unset.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from typing import Protocol

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.api.deps import get_session
from backend.core.config import Settings
from backend.core.security import create_token, hash_password
from backend.database.base import Base
from backend.main import create_app
from backend.models.user import User, UserRole
from backend.repositories.customer import CustomerRepository
from backend.repositories.job import JobRepository
from backend.repositories.job_assignment import JobAssignmentRepository
from backend.repositories.job_status_event import JobStatusEventRepository
from backend.repositories.user import UserRepository
from backend.repositories.vehicle import VehicleRepository
from backend.services.job import JobService

SQLITE_URL = "sqlite+aiosqlite:///:memory:"


class MakeUser(Protocol):
    """Signature of the ``make_user`` factory fixture."""

    def __call__(
        self,
        *,
        email: str = ...,
        role: UserRole = ...,
        full_name: str = ...,
        is_active: bool = ...,
    ) -> Awaitable[User]:
        """Persist and return a user."""
        ...


@pytest.fixture
def settings() -> Settings:
    """Return settings suitable for tests, independent of the ambient env."""
    return Settings(
        environment="test",
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        jwt_secret_key="test-signing-key-long-enough-to-pass-validation",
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


# --- Authentication fixtures ---------------------------------------------

# Hashing is deliberately slow. Every test user shares one password so the cost
# is paid once per session rather than once per user.
TEST_PASSWORD = "correct-horse-battery-staple"


@pytest.fixture(scope="session")
def test_password_hash() -> str:
    """Return a cached Argon2 hash of :data:`TEST_PASSWORD`."""
    return hash_password(TEST_PASSWORD)


@pytest.fixture
def make_user(sqlite_session: AsyncSession, test_password_hash: str) -> MakeUser:
    """Return a factory that persists a user with a known password."""

    async def factory(
        *,
        email: str = "staff@workshop.example",
        role: UserRole = UserRole.RECEPTION,
        full_name: str = "Test Staff",
        is_active: bool = True,
    ) -> User:
        user = User(
            email=email,
            full_name=full_name,
            hashed_password=test_password_hash,
            role=role,
            is_active=is_active,
        )
        sqlite_session.add(user)
        await sqlite_session.flush()
        await sqlite_session.refresh(user)
        return user

    return factory


@pytest.fixture
def auth_headers(settings: Settings) -> Callable[[User], dict[str, str]]:
    """Return a helper that builds an ``Authorization`` header for a user."""

    def build(user: User) -> dict[str, str]:
        token, _, _ = create_token(
            subject=str(user.id),
            token_type="access",
            settings=settings,
            extra_claims={"role": user.role.value},
        )
        return {"Authorization": f"Bearer {token}"}

    return build


@pytest.fixture
def job_service(sqlite_session: AsyncSession, settings: Settings) -> JobService:
    """Return a job service backed by the in-memory database.

    Lives here rather than beside the tests that use it: the service has
    collaborators added to it most milestones, and three copies of this wiring
    is three places to forget.
    """
    return JobService(
        jobs=JobRepository(sqlite_session),
        customers=CustomerRepository(sqlite_session),
        vehicles=VehicleRepository(sqlite_session),
        assignments=JobAssignmentRepository(sqlite_session),
        events=JobStatusEventRepository(sqlite_session),
        users=UserRepository(sqlite_session),
        settings=settings,
    )
