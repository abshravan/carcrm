"""Job request and response schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.models.job import JobSource, JobStatus, VisitReason

if TYPE_CHECKING:
    from backend.models.job import Job
    from backend.models.job_assignment import JobAssignment
    from backend.models.job_status_event import JobStatusEvent

DESCRIPTION_MAX_LENGTH = 2000

# One place decides what each reason is called, so the kiosk, the staff screens
# and the API cannot drift apart.
VISIT_REASON_LABELS: dict[VisitReason, str] = {
    VisitReason.ACCIDENT_REPAIR: "Accident damage",
    VisitReason.DENT_OR_SCRATCH: "Dent or scratch",
    VisitReason.PAINTWORK: "Paintwork or respray",
    VisitReason.INSURANCE_CLAIM: "Insurance claim",
    VisitReason.ESTIMATE_ONLY: "Estimate only",
    VisitReason.OTHER: "Something else",
}

JOB_STATUS_LABELS: dict[JobStatus, str] = {
    JobStatus.REQUESTED: "Awaiting reception",
    JobStatus.ACCEPTED: "Accepted",
    JobStatus.IN_PROGRESS: "In progress",
    JobStatus.READY: "Ready for collection",
    JobStatus.DELIVERED: "Delivered",
    JobStatus.CANCELLED: "Cancelled",
}


class VisitReasonOption(BaseModel):
    """A selectable visit reason, with the wording to show."""

    value: VisitReason
    label: str
    requires_description: bool = Field(
        description="True when the customer must say more before continuing."
    )


class JobCustomerSummary(BaseModel):
    """The customer on a job, summarised."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    phone: str


class JobVehicleSummary(BaseModel):
    """The vehicle on a job, summarised."""

    id: uuid.UUID
    registration_display: str
    description: str


class JobRead(BaseModel):
    """A job as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    reference: str = Field(description="Short human-readable identity, e.g. J-00042.")
    status: JobStatus
    status_label: str
    visit_reason: VisitReason
    visit_reason_label: str
    description: str | None
    source: JobSource
    cancellation_reason: str | None
    accepted_at: datetime | None
    accepted_by_name: str | None = Field(
        default=None, description="Who took the job in. Null until it is accepted."
    )
    estimated_completion: date | None = Field(
        default=None, description="The day the customer can expect it back."
    )
    assigned_technician_id: uuid.UUID | None = Field(
        default=None, description="Who is on it now. Null when nobody is."
    )
    assigned_technician_name: str | None = None
    assigned_at: datetime | None = Field(
        default=None, description="When the current technician was put on it."
    )
    started_at: datetime | None = Field(
        default=None,
        description="When a technician picked it up. Distinct from being assigned it.",
    )
    ready_at: datetime | None = Field(
        default=None, description="When the work was finished and the vehicle could be collected."
    )
    delivered_at: datetime | None = Field(
        default=None, description="When the customer took it away."
    )
    customer: JobCustomerSummary
    vehicle: JobVehicleSummary
    created_by_name: str | None = Field(
        default=None, description="Null when the request came from the kiosk."
    )
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, job: Job, *, region: str) -> JobRead:
        """Build a response from a ``Job`` with its relations eager-loaded."""
        from backend.core.registration import format_registration_for_display

        assignment = job.active_assignment

        return cls(
            id=job.id,
            reference=job.reference,
            status=job.status,
            status_label=JOB_STATUS_LABELS[job.status],
            visit_reason=job.visit_reason,
            visit_reason_label=VISIT_REASON_LABELS[job.visit_reason],
            description=job.description,
            source=job.source,
            cancellation_reason=job.cancellation_reason,
            accepted_at=job.accepted_at,
            accepted_by_name=job.accepted_by.full_name if job.accepted_by else None,
            estimated_completion=job.estimated_completion,
            assigned_technician_id=assignment.technician_id if assignment else None,
            assigned_technician_name=assignment.technician.full_name if assignment else None,
            assigned_at=assignment.assigned_at if assignment else None,
            started_at=job.started_at,
            ready_at=job.ready_at,
            delivered_at=job.delivered_at,
            customer=JobCustomerSummary.model_validate(job.customer),
            vehicle=JobVehicleSummary(
                id=job.vehicle.id,
                registration_display=format_registration_for_display(
                    job.vehicle.registration, region=region
                ),
                description=f"{job.vehicle.make} {job.vehicle.model}",
            ),
            created_by_name=job.created_by.full_name if job.created_by else None,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )


class JobCreate(BaseModel):
    """Payload for booking a vehicle in."""

    customer_id: uuid.UUID
    vehicle_id: uuid.UUID
    visit_reason: VisitReason
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)

    @field_validator("description")
    @classmethod
    def _blank_becomes_null(cls, value: str | None) -> str | None:
        """Store an empty description as NULL rather than an empty string."""
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None


class KioskJobCreate(BaseModel):
    """Payload for a job requested at the terminal.

    The customer is not sent: it is derived from the vehicle, so a terminal
    cannot book a car in against someone else.
    """

    vehicle_id: uuid.UUID
    visit_reason: VisitReason
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)

    @field_validator("description")
    @classmethod
    def _blank_becomes_null(cls, value: str | None) -> str | None:
        """Store an empty description as NULL."""
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None


class JobCancel(BaseModel):
    """Payload for withdrawing a job."""

    reason: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)


class JobAccept(BaseModel):
    """Payload for reception taking a job in."""

    estimated_completion: date | None = Field(
        default=None,
        description=(
            "Optional: reception often cannot promise a day until the vehicle "
            "has been looked at. It can be set later."
        ),
    )


class JobEstimateUpdate(BaseModel):
    """Payload for setting or clearing the estimated completion date."""

    estimated_completion: date | None


class JobAssign(BaseModel):
    """Payload for putting a technician on a job."""

    technician_id: uuid.UUID
    note: str | None = Field(
        default=None,
        max_length=DESCRIPTION_MAX_LENGTH,
        description="Why, in the advisor's words: 'back from paint', 'Sam is off sick'.",
    )

    @field_validator("note")
    @classmethod
    def _blank_becomes_null(cls, value: str | None) -> str | None:
        """Store an empty note as NULL rather than an empty string."""
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None


class JobUnassign(BaseModel):
    """Payload for taking a technician off a job."""

    note: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)

    @field_validator("note")
    @classmethod
    def _blank_becomes_null(cls, value: str | None) -> str | None:
        """Store an empty note as NULL."""
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None


class JobAssignmentRead(BaseModel):
    """One spell of work, as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    technician_id: uuid.UUID
    technician_name: str
    assigned_by_name: str | None = Field(
        default=None, description="The advisor who made the decision."
    )
    assigned_at: datetime
    unassigned_at: datetime | None = Field(
        default=None, description="Null while this technician is still on the job."
    )
    is_active: bool
    note: str | None

    @classmethod
    def from_model(cls, assignment: JobAssignment) -> JobAssignmentRead:
        """Build a response from a ``JobAssignment`` with its relations loaded."""
        return cls(
            id=assignment.id,
            technician_id=assignment.technician_id,
            technician_name=assignment.technician.full_name,
            assigned_by_name=(assignment.assigned_by.full_name if assignment.assigned_by else None),
            assigned_at=assignment.assigned_at,
            unassigned_at=assignment.unassigned_at,
            is_active=assignment.is_active,
            note=assignment.note,
        )


class JobNote(BaseModel):
    """Payload for a status change that may carry an explanation."""

    note: str | None = Field(
        default=None,
        max_length=DESCRIPTION_MAX_LENGTH,
        description="Optional: 'waiting on a wing mirror', 'collected by the customer's son'.",
    )

    @field_validator("note")
    @classmethod
    def _blank_becomes_null(cls, value: str | None) -> str | None:
        """Store an empty note as NULL rather than an empty string."""
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None


class JobStatusEventRead(BaseModel):
    """One entry in a job's timeline."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    from_status: JobStatus | None = Field(
        default=None, description="Null on the first entry — a new job came from nowhere."
    )
    from_status_label: str | None = None
    to_status: JobStatus
    to_status_label: str
    changed_by_name: str | None = Field(
        default=None, description="Null when nobody was signed in, e.g. a kiosk booking."
    )
    note: str | None
    occurred_at: datetime

    @classmethod
    def from_model(cls, event: JobStatusEvent) -> JobStatusEventRead:
        """Build a response from a ``JobStatusEvent`` with its relations loaded."""
        return cls(
            id=event.id,
            from_status=event.from_status,
            from_status_label=(JOB_STATUS_LABELS[event.from_status] if event.from_status else None),
            to_status=event.to_status,
            to_status_label=JOB_STATUS_LABELS[event.to_status],
            changed_by_name=event.changed_by.full_name if event.changed_by else None,
            note=event.note,
            occurred_at=event.occurred_at,
        )


class TechnicianRead(BaseModel):
    """A technician, with how much work is on their bench."""

    id: uuid.UUID
    full_name: str
    email: str
    active_jobs: int = Field(
        description="Assignable jobs currently on this technician — what an advisor divides by."
    )


# What a customer is told each stage means. Deliberately not the staff labels:
# "Awaiting reception" is workshop vocabulary, and a customer reading it on
# their phone wants to know what is happening to their car, not what is on
# somebody's queue.
CUSTOMER_STATUS_LABELS: dict[JobStatus, str] = {
    JobStatus.REQUESTED: "Booked in",
    JobStatus.ACCEPTED: "Accepted by the workshop",
    JobStatus.IN_PROGRESS: "Being worked on",
    JobStatus.READY: "Ready to collect",
    JobStatus.DELIVERED: "Collected",
    JobStatus.CANCELLED: "Cancelled",
}

CUSTOMER_STATUS_DETAIL: dict[JobStatus, str] = {
    JobStatus.REQUESTED: "We have your request and will look at it shortly.",
    JobStatus.ACCEPTED: "Your vehicle is booked in and waiting to be started.",
    JobStatus.IN_PROGRESS: "One of our technicians is working on your vehicle.",
    JobStatus.READY: "The work is finished. Your vehicle is ready to collect.",
    JobStatus.DELIVERED: "This job is complete. Thank you.",
    JobStatus.CANCELLED: "This job was cancelled. Please contact us if that is unexpected.",
}


class PublicJobEvent(BaseModel):
    """One stage on the customer's view of the timeline.

    Carries the stage and when it happened, and nothing else. Notes are
    withheld on purpose — they are written by staff for staff, and there is no
    way to tell "blended into the wing" from something never meant to leave the
    workshop. Showing customer-safe updates needs notes *marked* as customer
    safe, which is a feature in its own right, not a field to reuse.
    """

    status: JobStatus
    label: str
    occurred_at: datetime

    @classmethod
    def from_model(cls, event: JobStatusEvent) -> PublicJobEvent:
        """Build a customer-facing entry from a status event."""
        return cls(
            status=event.to_status,
            label=CUSTOMER_STATUS_LABELS[event.to_status],
            occurred_at=event.occurred_at,
        )


class PublicJobRead(BaseModel):
    """A job as shown to the customer holding its tracking link.

    A separate model rather than a filtered ``JobRead``, because the difference
    is the point: everything absent here is absent by decision. No staff names,
    no internal notes, no cancellation reason, no phone number, no assignment,
    and no identifiers that would let the holder of one link reach anything
    else. Adding a field to ``JobRead`` must not silently publish it.
    """

    reference: str
    status: JobStatus
    status_label: str = Field(description="In the customer's words, not the workshop's.")
    status_detail: str = Field(description="A sentence explaining what that means for them.")
    visit_reason_label: str
    registration: str
    vehicle_description: str
    estimated_completion: date | None = Field(
        default=None, description="The day promised, if one has been promised."
    )
    is_finished: bool = Field(description="True once there is nothing further to wait for.")
    timeline: list[PublicJobEvent]

    @classmethod
    def from_model(cls, job: Job, events: list[JobStatusEvent], *, region: str) -> PublicJobRead:
        """Build the customer's view of a job and its history."""
        from backend.core.registration import format_registration_for_display

        return cls(
            reference=job.reference,
            status=job.status,
            status_label=CUSTOMER_STATUS_LABELS[job.status],
            status_detail=CUSTOMER_STATUS_DETAIL[job.status],
            visit_reason_label=VISIT_REASON_LABELS[job.visit_reason],
            registration=format_registration_for_display(job.vehicle.registration, region=region),
            vehicle_description=f"{job.vehicle.make} {job.vehicle.model}",
            estimated_completion=job.estimated_completion,
            is_finished=job.status in {JobStatus.DELIVERED, JobStatus.CANCELLED},
            timeline=[PublicJobEvent.from_model(event) for event in events],
        )


class JobCreated(JobRead):
    """A job, plus the tracking token minted when it was created.

    A distinct response model rather than an optional field on ``JobRead``,
    because the token genuinely exists in exactly one response and nowhere
    else. Declaring it on the shared model would put a permanently-null field
    on every list row and invite somebody to wonder why it is never populated.
    """

    tracking_token: str = Field(
        description="Shown once. Only its digest is stored, so it cannot be fetched again."
    )

    @classmethod
    def from_created(cls, job: Job, token: str, *, region: str) -> JobCreated:
        """Build the creation response from the job and its new token."""
        return cls(**JobRead.from_model(job, region=region).model_dump(), tracking_token=token)


class TrackingLink(BaseModel):
    """A freshly issued tracking token.

    Returned once, at the moment it is minted. Only the digest is stored, so
    this value cannot be fetched again — asking for the link a second time
    issues a new one and stops the old one working.
    """

    token: str = Field(description="Put this in the tracking URL. Shown once and never again.")


class JobStatusCount(BaseModel):
    """How many jobs sit in one status."""

    status: JobStatus
    label: str
    count: int


class JobSummary(BaseModel):
    """The counts a dashboard opens with."""

    counts: list[JobStatusCount]
    awaiting_reception: int = Field(description="Jobs nobody has taken in yet.")
    open_total: int = Field(description="Everything still live in the workshop.")
    overdue: int = Field(description="Open jobs whose estimated completion date has passed.")
    unassigned: int = Field(
        default=0,
        description="Jobs ready to be worked on with nobody on them — the workshop's queue.",
    )
    ready_for_collection: int = Field(
        default=0,
        description="Finished work waiting for the customer — reception's handover queue.",
    )
