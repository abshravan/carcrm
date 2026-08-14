"""Data access for job status events."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models.job_status_event import JobStatusEvent
from backend.repositories.base import BaseRepository


class JobStatusEventRepository(BaseRepository[JobStatusEvent]):
    """Queries over the ``job_status_events`` table."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, JobStatusEvent)

    async def timeline_for_job(self, job_id: uuid.UUID) -> list[JobStatusEvent]:
        """Return every status this job has held, oldest first.

        Ordered by ``occurred_at`` with ``created_at`` as the tie-break: two
        events can share a timestamp when a single request moves a job twice,
        and a timeline that renders out of order reads as though the workshop
        did things backwards.
        """
        stmt = (
            select(JobStatusEvent)
            .where(JobStatusEvent.job_id == job_id)
            .order_by(JobStatusEvent.occurred_at, JobStatusEvent.created_at)
            .options(selectinload(JobStatusEvent.changed_by))
        )
        return list((await self._session.scalars(stmt)).all())
