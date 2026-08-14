"""Job model.

A job is one visit: this customer brought this vehicle in for this reason. It
is the record the rest of the system hangs off — Milestone 6 accepts it,
Milestone 7 assigns it, Milestone 9 tracks its progress, Milestone 13 reports
on it.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Date, DateTime, Enum, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from backend.models.customer import Customer
    from backend.models.job_assignment import JobAssignment
    from backend.models.job_status_event import JobStatusEvent
    from backend.models.user import User
    from backend.models.vehicle import Vehicle

# The reference sequence, created by migration 0006. Referenced by name in the
# repository rather than declared on the column, because the value is needed in
# Python to build the human-readable reference.
JOB_REFERENCE_SEQUENCE = "job_reference_seq"


class VisitReason(enum.StrEnum):
    """Why the vehicle was brought in.

    A fixed set rather than a lookup table. Managing reasons is its own feature
    with its own admin screen; until a workshop asks for that, an enum is the
    simpler thing that reads correctly in the API and the kiosk. Adding a
    member later is one small migration.
    """

    ACCIDENT_REPAIR = "accident_repair"
    DENT_OR_SCRATCH = "dent_or_scratch"
    PAINTWORK = "paintwork"
    INSURANCE_CLAIM = "insurance_claim"
    ESTIMATE_ONLY = "estimate_only"
    OTHER = "other"


class JobStatus(enum.StrEnum):
    """Where a job has got to.

    The whole vocabulary is declared here even though Milestone 5 only *moves*
    a job between ``REQUESTED`` and ``CANCELLED``. Naming the lifecycle once is
    data modelling, not building ahead: the alternative is a migration altering
    the enum type at every milestone from 6 to 10.
    """

    REQUESTED = "requested"  # created; nobody has looked at it yet
    ACCEPTED = "accepted"  # reception took it in — Milestone 6
    IN_PROGRESS = "in_progress"  # a technician is working on it — Milestone 8
    READY = "ready"  # work finished, awaiting collection — Milestone 9
    DELIVERED = "delivered"  # handed back to the customer — Milestone 9
    CANCELLED = "cancelled"  # withdrawn before completion


class JobSource(enum.StrEnum):
    """Where the request came from.

    Recorded now because it is free at creation time and impossible to
    reconstruct later. Milestone 13 will want to know how much of the workload
    arrives through the kiosk.
    """

    KIOSK = "kiosk"
    RECEPTION = "reception"


# Jobs that still represent live work. Used by the "one open job per vehicle"
# rule, the dashboard counts and the overdue check, so it is named once.
OPEN_STATUSES: frozenset[JobStatus] = frozenset(
    {JobStatus.REQUESTED, JobStatus.ACCEPTED, JobStatus.IN_PROGRESS, JobStatus.READY}
)


# Jobs a technician can usefully be put on. Narrower than OPEN_STATUSES at both
# ends: a REQUESTED job has not been taken in, so there is nothing to promise
# anybody's time to, and a READY one is finished — assigning it would put work
# on a bench that does not exist.
ASSIGNABLE_STATUSES: frozenset[JobStatus] = frozenset({JobStatus.ACCEPTED, JobStatus.IN_PROGRESS})


# What each status may become. Declared as data rather than scattered through
# ``if`` statements: from here to Milestone 9 the lifecycle grows one step at a
# time, and a table is far easier to review than a chain of conditionals.
#
# Cancellation is reachable from every live state and from none of the closed
# ones — a delivered job cannot be withdrawn, only recorded.
ALLOWED_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.REQUESTED: frozenset({JobStatus.ACCEPTED, JobStatus.CANCELLED}),
    JobStatus.ACCEPTED: frozenset({JobStatus.IN_PROGRESS, JobStatus.CANCELLED}),
    JobStatus.IN_PROGRESS: frozenset({JobStatus.READY, JobStatus.CANCELLED}),
    JobStatus.READY: frozenset({JobStatus.DELIVERED, JobStatus.CANCELLED}),
    JobStatus.DELIVERED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}


class Job(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One visit by one vehicle."""

    __tablename__ = "jobs"
    __table_args__ = (
        # The reception and workshop dashboards both filter by status, usually
        # narrowed to one customer or vehicle.
        Index("ix_jobs_status", "status"),
        Index("ix_jobs_customer_id", "customer_id"),
        Index("ix_jobs_vehicle_id", "vehicle_id"),
    )

    # Staff say job numbers out loud — "where are we on J-00042?" — so the
    # record needs a short human-readable identity alongside its UUID.
    reference_number: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    reference: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)

    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
    )
    vehicle_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vehicles.id", ondelete="RESTRICT"),
        nullable=False,
    )

    visit_reason: Mapped[VisitReason] = mapped_column(
        Enum(VisitReason, name="visit_reason", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    # What the customer actually said, in their words. Required for OTHER,
    # optional otherwise — enforced in the service, where the rule is readable.
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, name="job_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=JobStatus.REQUESTED,
    )
    source: Mapped[JobSource] = mapped_column(
        Enum(JobSource, name="job_source", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )

    # Null when the request came from the kiosk: no member of staff created it.
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # --- Acceptance (Milestone 6) ----------------------------------------
    # Recorded rather than inferred from updated_at: reception needs to know
    # who took a job in and when, long after the row has been touched again.
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # A date, not a timestamp: the answer to "when will it be ready?" is a day,
    # and pretending to an hour would be a promise the workshop cannot keep.
    estimated_completion: Mapped[date | None] = mapped_column(Date, nullable=True)

    # --- Work (Milestones 8 and 9) ---------------------------------------
    # When each stage actually happened. These are the same facts as the
    # job_status_events rows, denormalised onto the job: the row answers
    # "where is this now?" without a join, which every dashboard needs, and
    # the log answers "how did it get here?", which none of them do. Both are
    # written by the same service method in one transaction.
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    cancellation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Customer tracking (Milestone 10) --------------------------------
    # SHA-256 of the token in the customer's tracking URL. Only the digest is
    # stored, so a leaked table yields no working links — and so the plaintext
    # cannot be looked up later, which is why re-issuing a link necessarily
    # invalidates the old one.
    #
    # Nullable: jobs that predate the feature have no link until somebody asks
    # for one. Unique, because the token is what identifies the job on a page
    # with no other credential.
    tracking_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)

    customer: Mapped[Customer] = relationship(lazy="raise")
    vehicle: Mapped[Vehicle] = relationship(lazy="raise")
    created_by: Mapped[User | None] = relationship(lazy="raise", foreign_keys=[created_by_user_id])
    accepted_by: Mapped[User | None] = relationship(
        lazy="raise", foreign_keys=[accepted_by_user_id]
    )

    # Every spell anybody has spent on this job, oldest first — the history.
    assignments: Mapped[list[JobAssignment]] = relationship(
        lazy="raise",
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="JobAssignment.assigned_at",
    )
    # Every status this job has held, oldest first — the timeline.
    status_events: Mapped[list[JobStatusEvent]] = relationship(
        lazy="raise",
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="JobStatusEvent.occurred_at",
    )
    # The one that is still open, which is what every screen actually asks for.
    # A filtered view of the same rows rather than a second column: viewonly,
    # so there is still exactly one way to change who is on a job.
    active_assignment: Mapped[JobAssignment | None] = relationship(
        primaryjoin=("and_(Job.id == JobAssignment.job_id, JobAssignment.unassigned_at.is_(None))"),
        viewonly=True,
        uselist=False,
        lazy="raise",
    )

    @property
    def is_open(self) -> bool:
        """Return ``True`` while the job is still live work."""
        return self.status not in {JobStatus.DELIVERED, JobStatus.CANCELLED}

    def __repr__(self) -> str:
        """Return a debug representation."""
        return f"<Job {self.reference} {self.status.value}>"
