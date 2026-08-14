"""Job status event model.

Every status a job has ever held, in order, with who moved it and why. The
lifecycle stops being a column you read and becomes a history you can show
somebody — which is what Milestone 10 hands the customer and what Milestone 13
measures.

The columns on ``jobs`` (``accepted_at``, ``started_at``, ``ready_at``,
``delivered_at``) are the same facts denormalised onto the row. That is a real
duplication and it is deliberate: the row answers "where is this now?" without
a join, which every dashboard query needs, and the log answers "how did it get
here?", which no dashboard query needs. Both are written by the same service
method inside one transaction, so they cannot drift without a bug — and there
is a test pinning them together.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from backend.models.job import JobStatus

if TYPE_CHECKING:
    from backend.models.job import Job
    from backend.models.user import User


class JobStatusEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One movement of one job from one status to another."""

    __tablename__ = "job_status_events"
    __table_args__ = (
        # Every read of this table is "the history of one job, in order".
        Index("ix_job_status_events_job_id_occurred_at", "job_id", "occurred_at"),
    )

    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Null on the first event only: a job that has just been created came from
    # nowhere, and inventing a "from" would make the timeline read as though
    # something preceded the customer walking in.
    from_status: Mapped[JobStatus | None] = mapped_column(
        Enum(JobStatus, name="job_status", values_callable=lambda e: [m.value for m in e]),
        nullable=True,
    )
    to_status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, name="job_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )

    # Null when nobody was signed in — a kiosk booking has no staff author.
    # SET NULL rather than RESTRICT: unlike an assignment, this row still says
    # something useful when the person who did it has left the company.
    changed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Why, in the workshop's words: "waiting on a wing mirror", "collected by
    # the customer's son". Shown to staff, and to the customer in Milestone 10.
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Recorded explicitly rather than leaning on created_at. The two are equal
    # today, but created_at is infrastructure — anything that ever rewrites a
    # row would move it — and this is the timeline's actual subject.
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    job: Mapped[Job] = relationship(lazy="raise", back_populates="status_events")
    changed_by: Mapped[User | None] = relationship(lazy="raise")

    def __repr__(self) -> str:
        """Return a debug representation."""
        came_from = self.from_status.value if self.from_status else "new"
        return f"<JobStatusEvent {came_from} → {self.to_status.value}>"
