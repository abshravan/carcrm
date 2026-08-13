"""Job request and response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.models.job import JobSource, JobStatus, VisitReason

if TYPE_CHECKING:
    from backend.models.job import Job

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
