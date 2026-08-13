"""Generic repository.

The repository pattern gives services a persistence interface they can be
tested against, and keeps SQLAlchemy imports out of the service layer. This
base carries only the four operations every resource needs; anything
resource-specific belongs in the concrete subclass, not here.
"""

from __future__ import annotations

from typing import Any, Generic, TypeVar

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """CRUD operations shared by all repositories.

    Args:
        session: The unit-of-work session for the current request.
        model: The ORM class this repository reads and writes.
    """

    def __init__(self, session: AsyncSession, model: type[ModelT]) -> None:
        self._session = session
        self._model = model

    async def get(self, entity_id: Any) -> ModelT | None:
        """Return the record with ``entity_id``, or ``None`` when absent."""
        return await self._session.get(self._model, entity_id)

    async def list(self, *, limit: int = 50, offset: int = 0) -> tuple[list[ModelT], int]:
        """Return one page of records plus the total count.

        Returning the count alongside the page keeps callers from issuing a
        second query just to fill in pagination metadata.
        """
        page_stmt = select(self._model).limit(limit).offset(offset)
        count_stmt = select(func.count()).select_from(self._model)

        records = list((await self._session.scalars(page_stmt)).all())
        total = (await self._session.scalar(count_stmt)) or 0
        return records, total

    async def add(self, entity: ModelT) -> ModelT:
        """Stage ``entity`` for insertion and populate its generated columns.

        Flushes but does not commit: the transaction is owned by the request.
        """
        self._session.add(entity)
        await self._session.flush()
        await self._session.refresh(entity)
        return entity

    async def delete(self, entity: ModelT) -> None:
        """Stage ``entity`` for deletion."""
        await self._session.delete(entity)
        await self._session.flush()

    async def save(self, entity: ModelT) -> ModelT:
        """Persist changes to an already-loaded entity and reload it.

        The refresh is not optional. Columns the database computes — notably
        ``updated_at`` via ``onupdate`` — are expired by the UPDATE, so the
        next attribute access would emit a lazy SELECT. In async SQLAlchemy
        that raises ``MissingGreenlet`` if it happens outside a coroutine,
        which is exactly where response serialisation runs. Loading them here,
        while still awaited, is what keeps that from becoming a 500.
        """
        await self._session.flush()
        await self._session.refresh(entity)
        return entity
