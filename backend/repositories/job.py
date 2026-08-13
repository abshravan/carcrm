"""Data access for jobs."""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import ColumnElement, Select, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models.customer import Customer
from backend.models.job import JOB_REFERENCE_SEQUENCE, OPEN_STATUSES, Job, JobStatus
from backend.models.vehicle import Vehicle
from backend.repositories.base import BaseRepository


class JobRepository(BaseRepository[Job]):
    """Queries over the ``jobs`` table."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Job)

    async def next_reference_number(self) -> int:
        """Allocate the next job reference number.

        Uses the PostgreSQL sequence, which is the only way to hand out a
        monotonic number without two concurrent bookings colliding.

        SQLite has no sequences, so the unit-test path falls back to
        ``MAX + 1``. That fallback is racy and exists purely so the suite can
        run without a database server; production always takes the sequence
        branch, and the unique constraint on ``reference_number`` is what makes
        the difference safe to reason about.
        """
        if self._session.bind is not None and self._session.bind.dialect.name == "postgresql":
            value = await self._session.scalar(text(f"SELECT nextval('{JOB_REFERENCE_SEQUENCE}')"))
            return int(value or 1)

        highest = await self._session.scalar(select(func.max(Job.reference_number)))
        return int(highest or 0) + 1

    @staticmethod
    def _with_relations(stmt: Select[tuple[Job]]) -> Select[tuple[Job]]:
        """Attach the eager loads every job read needs.

        The relationships are ``lazy="raise"``, so a missing load fails
        immediately rather than becoming an N+1 or a ``MissingGreenlet``
        during serialisation.
        """
        return stmt.options(
            selectinload(Job.customer),
            selectinload(Job.vehicle).selectinload(Vehicle.customer),
            selectinload(Job.created_by),
            selectinload(Job.accepted_by),
        )

    async def get_loaded(self, job_id: uuid.UUID) -> Job | None:
        """Return a job with its customer, vehicle and author, or ``None``."""
        stmt = self._with_relations(select(Job).where(Job.id == job_id))
        return (await self._session.scalars(stmt)).first()

    async def get_by_reference(self, reference: str) -> Job | None:
        """Return the job with this reference, or ``None``."""
        stmt = self._with_relations(select(Job).where(Job.reference == reference.upper()))
        return (await self._session.scalars(stmt)).first()

    async def search(
        self,
        *,
        term: str | None = None,
        statuses: list[JobStatus] | None = None,
        customer_id: uuid.UUID | None = None,
        vehicle_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        """Return one page of jobs, newest first, plus the total count."""
        stmt = select(Job).join(Job.customer).join(Job.vehicle)
        count_stmt = (
            select(func.count())
            .select_from(Job)
            .join(Customer, Job.customer_id == Customer.id)
            .join(Vehicle, Job.vehicle_id == Vehicle.id)
        )

        if statuses:
            stmt = stmt.where(Job.status.in_(statuses))
            count_stmt = count_stmt.where(Job.status.in_(statuses))

        if customer_id is not None:
            stmt = stmt.where(Job.customer_id == customer_id)
            count_stmt = count_stmt.where(Job.customer_id == customer_id)

        if vehicle_id is not None:
            stmt = stmt.where(Job.vehicle_id == vehicle_id)
            count_stmt = count_stmt.where(Job.vehicle_id == vehicle_id)

        if term:
            condition = self._match(term)
            stmt = stmt.where(condition)
            count_stmt = count_stmt.where(condition)

        # Newest first: a dashboard is about what just came in, not what is
        # oldest, and the reference number is a reliable arrival order.
        stmt = (
            self._with_relations(stmt)
            .order_by(Job.reference_number.desc())
            .limit(limit)
            .offset(offset)
        )
        records = list((await self._session.scalars(stmt)).all())
        total = (await self._session.scalar(count_stmt)) or 0
        return records, total

    async def count_by_status(self) -> dict[JobStatus, int]:
        """Return how many jobs sit in each status.

        One grouped query rather than one per status: a dashboard that opens
        with six round trips is a dashboard that feels slow.
        """
        stmt = select(Job.status, func.count()).group_by(Job.status)
        rows = (await self._session.execute(stmt)).all()
        counts = dict.fromkeys(JobStatus, 0)
        for status, count in rows:
            counts[status] = count
        return counts

    async def count_overdue(self, *, today: date) -> int:
        """Return how many open jobs have passed their estimated completion date."""
        stmt = (
            select(func.count())
            .select_from(Job)
            .where(
                Job.estimated_completion.is_not(None),
                Job.estimated_completion < today,
                Job.status.in_(OPEN_STATUSES),
            )
        )
        return int(await self._session.scalar(stmt) or 0)

    @staticmethod
    def _match(term: str) -> ColumnElement[bool]:
        """Build the search predicate for ``term``.

        Matches the job reference, the plate, or the customer's name — the
        three things someone at a desk is likely to have in front of them.
        """
        pattern = f"%{term.strip().lower()}%"
        plate_fragment = "".join(c for c in term.upper() if c.isalnum())

        return or_(
            func.lower(Job.reference).like(pattern),
            Vehicle.registration.like(f"%{plate_fragment}%"),
            func.lower(Customer.full_name).like(pattern),
        )
