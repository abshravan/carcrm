"""Tests for the generic repository, exercised against a throwaway model."""

from __future__ import annotations

from sqlalchemy import String
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, TimestampMixin
from backend.repositories.base import BaseRepository


class Widget(TimestampMixin, Base):
    """Test-only model. Exists to exercise BaseRepository without a real table."""

    __tablename__ = "widgets"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))


async def test_add_assigns_primary_key_and_timestamps(sqlite_session: AsyncSession) -> None:
    repo = BaseRepository(sqlite_session, Widget)

    widget = await repo.add(Widget(name="bumper"))

    assert widget.id is not None
    assert widget.created_at is not None
    assert widget.updated_at is not None


async def test_get_returns_the_stored_record(sqlite_session: AsyncSession) -> None:
    repo = BaseRepository(sqlite_session, Widget)
    stored = await repo.add(Widget(name="wing mirror"))

    fetched = await repo.get(stored.id)

    assert fetched is not None
    assert fetched.name == "wing mirror"


async def test_get_returns_none_for_a_missing_record(sqlite_session: AsyncSession) -> None:
    repo = BaseRepository(sqlite_session, Widget)
    assert await repo.get(9999) is None


async def test_list_paginates_and_reports_the_total(sqlite_session: AsyncSession) -> None:
    repo = BaseRepository(sqlite_session, Widget)
    for index in range(5):
        await repo.add(Widget(name=f"part-{index}"))

    page, total = await repo.list(limit=2, offset=2)

    assert total == 5
    assert len(page) == 2


async def test_list_on_empty_table_returns_no_rows(sqlite_session: AsyncSession) -> None:
    repo = BaseRepository(sqlite_session, Widget)

    page, total = await repo.list()

    assert page == []
    assert total == 0


async def test_offset_beyond_the_end_returns_an_empty_page(sqlite_session: AsyncSession) -> None:
    repo = BaseRepository(sqlite_session, Widget)
    await repo.add(Widget(name="only one"))

    page, total = await repo.list(limit=10, offset=50)

    assert page == []
    assert total == 1


async def test_delete_removes_the_record(sqlite_session: AsyncSession) -> None:
    repo = BaseRepository(sqlite_session, Widget)
    widget = await repo.add(Widget(name="doomed"))

    await repo.delete(widget)

    assert await repo.get(widget.id) is None


async def test_save_reloads_server_generated_columns(sqlite_session: AsyncSession) -> None:
    """Regression: ``updated_at`` is expired by the UPDATE that sets it.

    Without the refresh inside ``save``, the next attribute access emits a lazy
    SELECT. Under async SQLAlchemy that raises ``MissingGreenlet`` wherever it
    happens outside a coroutine — response serialisation, for instance — so a
    routine PATCH would return 500.
    """
    repo = BaseRepository(sqlite_session, Widget)
    widget = await repo.add(Widget(name="before"))

    widget.name = "after"
    await repo.save(widget)

    # Reading these must not trigger further IO.
    assert widget.name == "after"
    assert widget.updated_at is not None
    assert widget.created_at is not None
