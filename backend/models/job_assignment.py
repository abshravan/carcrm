"""Job assignment model.

Who is working on a job, and who was working on it before. A row is opened when
an advisor puts a technician on a job and closed when they come off it, so the
table is a history rather than a current state.

A column on ``jobs`` would have been smaller. It would also lose the previous
technician the moment anybody was swapped out — and swapping people is normal:
someone is off sick, a paint job goes to whoever is free. Milestone 13 reports
on technician workload, which is a question about the past, so the past has to
survive.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from backend.models.job import Job
    from backend.models.user import User

# What makes an assignment current. Named once because the partial index, the
# migration and every "who is on this job" query all have to agree.
ACTIVE_ONLY = "unassigned_at IS NULL"


class JobAssignment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One spell of one technician working on one job."""

    __tablename__ = "job_assignments"
    __table_args__ = (
        # One technician on a job at a time. A partial index is the only way to
        # say "unique among the live rows" — a plain unique constraint on
        # job_id would forbid the history this table exists to keep.
        #
        # Enforced by the database, not only by the service: a reassignment is
        # a close-then-open pair, and two advisors pressing Assign at the same
        # moment would otherwise leave a job with two technicians and no error.
        # ``text()`` rather than a bare string: the SQLite dialect compiles the
        # predicate as a SQL expression and cannot dispatch on a str, so a
        # plain string here fails at table-creation time — under the unit
        # tests, not in production, which is the wrong way round to find out.
        Index(
            "uq_job_assignments_one_active_per_job",
            "job_id",
            unique=True,
            postgresql_where=text(ACTIVE_ONLY),
            sqlite_where=text(ACTIVE_ONLY),
        ),
        # "What is on my bench?" — Milestone 8's first query, and the workload
        # counts an advisor assigns by.
        Index("ix_job_assignments_technician_id", "technician_id"),
        Index("ix_job_assignments_job_id", "job_id"),
        # A spell of work cannot end before it began. Cheap to state here; the
        # alternative is a negative duration surfacing in a Milestone 13 report
        # months later, when nobody remembers the assignment.
        CheckConstraint(
            "unassigned_at IS NULL OR unassigned_at >= assigned_at",
            name="ended_after_it_started",
        ),
    )

    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
    )

    # RESTRICT, unlike the SET NULL used for the staff who created or accepted
    # a job. Those columns are context: a job still means something when the
    # receptionist who typed it in has gone. This row *is* the technician —
    # nulling it would leave a record saying somebody unspecified worked on
    # something, which is worse than no record. Deactivate the account instead;
    # deleting a person who has touched work should fail loudly.
    technician_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    # Who made the decision. Context, so SET NULL.
    assigned_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Null while the technician is still on the job. This is the column the
    # partial index keys off, so it carries the meaning of "current".
    unassigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Why, in the advisor's words: "back from paint", "Sam is off sick".
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    job: Mapped[Job] = relationship(lazy="raise", back_populates="assignments")
    technician: Mapped[User] = relationship(lazy="raise", foreign_keys=[technician_id])
    assigned_by: Mapped[User | None] = relationship(
        lazy="raise", foreign_keys=[assigned_by_user_id]
    )

    @property
    def is_active(self) -> bool:
        """Return ``True`` while this technician is still on the job."""
        return self.unassigned_at is None

    def __repr__(self) -> str:
        """Return a debug representation."""
        state = "active" if self.is_active else "ended"
        return f"<JobAssignment job={self.job_id} technician={self.technician_id} {state}>"
