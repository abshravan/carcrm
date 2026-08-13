"""Async engine and session lifecycle.

The engine is created once per process and disposed on shutdown. Sessions are
per-request and handed to endpoints by dependency injection, never imported as
globals — that is what keeps services testable against a throwaway database.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from backend.core.config import Settings

logger = logging.getLogger(__name__)


class Database:
    """Owns the engine and session factory for one application instance.

    Holding these on an object rather than at module scope means a test can
    build its own :class:`Database` against SQLite or a scratch schema without
    monkeypatching module globals.
    """

    def __init__(self, settings: Settings) -> None:
        self._engine: AsyncEngine = create_async_engine(
            str(settings.database_url),
            echo=settings.database_echo,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_pre_ping=True,
        )
        self._session_factory = async_sessionmaker(
            bind=self._engine,
            expire_on_commit=False,
            autoflush=False,
        )
        logger.debug("Database engine created")

    @property
    def engine(self) -> AsyncEngine:
        """Return the underlying async engine."""
        return self._engine

    async def session(self) -> AsyncIterator[AsyncSession]:
        """Yield a session, committing on success and rolling back on error.

        The unit of work is the request: one session, one transaction. Endpoints
        therefore never call ``commit`` themselves.
        """
        async with self._session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def dispose(self) -> None:
        """Close all pooled connections."""
        await self._engine.dispose()
        logger.debug("Database engine disposed")
