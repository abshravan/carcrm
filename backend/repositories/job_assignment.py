"""Data access for job assignments."""

from __future__ import annotations

import uuid

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models.job import ASSIGNABLE_STATUSES, Job
from backend.models.job_assignment import JobAssignment
from backend.models.user import User, UserRole
from backend.repositories.base import BaseRepository


class JobAssignmentRepository(BaseRepository[JobAssignment]):
    """Queries over the ``job_assignments`` table."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, JobAssignment)

    @staticmethod
    def _with_relations(
        stmt: Select[tuple[JobAssignment]],
    ) -> Select[tuple[JobAssignment]]:
        """Attach the eager loads every assignment read needs.

        The relationships are ``lazy="raise"``, so a missing load fails
        immediately rather than becoming an N+1 or a ``MissingGreenlet`` during
        serialisation.
        """
        return stmt.options(
            selectinload(JobAssignment.technician),
            selectinload(JobAssignment.assigned_by),
        )

    async def active_for_job(self, job_id: uuid.UUID) -> JobAssignment | None:
        """Return the open assignment for a job, or ``None``."""
        stmt = self._with_relations(
            select(JobAssignment).where(
                JobAssignment.job_id == job_id,
                JobAssignment.unassigned_at.is_(None),
            )
        )
        return (await self._session.scalars(stmt)).first()

    async def history_for_job(self, job_id: uuid.UUID) -> list[JobAssignment]:
        """Return every spell of work on a job, oldest first."""
        stmt = self._with_relations(
            select(JobAssignment)
            .where(JobAssignment.job_id == job_id)
            .order_by(JobAssignment.assigned_at)
        )
        return list((await self._session.scalars(stmt)).all())

    async def active_counts_by_technician(self) -> dict[uuid.UUID, int]:
        """Return how many assignable jobs each technician currently holds.

        Joined to ``jobs`` and filtered to the assignable statuses rather than
        counting open assignment rows alone. The two differ: a job that was
        cancelled or delivered while somebody was on it keeps its open
        assignment row — nobody goes back to press Unassign on a car that has
        already been driven away — and counting those would show technicians
        as busier than they are, which is precisely the number an advisor is
        about to make a decision on.

        One grouped query, because the alternative is one per technician.
        """
        stmt = (
            select(JobAssignment.technician_id, func.count())
            .join(Job, JobAssignment.job_id == Job.id)
            .where(
                JobAssignment.unassigned_at.is_(None),
                Job.status.in_(ASSIGNABLE_STATUSES),
            )
            .group_by(JobAssignment.technician_id)
        )
        rows = (await self._session.execute(stmt)).all()
        return {technician_id: count for technician_id, count in rows}

    async def list_technicians(self) -> list[User]:
        """Return the active technicians, by name.

        Only active accounts: a deactivated technician cannot sign in to see
        the work, so offering them in a picker would create an assignment
        nobody will ever look at.
        """
        stmt = (
            select(User)
            .where(User.role == UserRole.TECHNICIAN, User.is_active.is_(True))
            .order_by(User.full_name)
        )
        return list((await self._session.scalars(stmt)).all())
