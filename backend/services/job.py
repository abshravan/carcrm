"""Job business rules.

Three rules carry the weight:

* a job's vehicle must belong to its customer — booking a car in against the
  wrong person is the kind of error that surfaces weeks later, at handover;
* both must be active, because a job is live work and archiving is how staff
  retire a record;
* "something else" needs the customer to say what.

Everything else here is bookkeeping around the status field, and Milestone 5
deliberately implements only two of its transitions.
"""

from __future__ import annotations

import logging
import uuid

from backend.core.config import Settings
from backend.core.exceptions import ConflictError, NotFoundError, ValidationError
from backend.models.job import Job, JobSource, JobStatus, VisitReason
from backend.models.user import User
from backend.repositories.customer import CustomerRepository
from backend.repositories.job import JobRepository
from backend.repositories.vehicle import VehicleRepository
from backend.schemas.job import VISIT_REASON_LABELS, JobCreate, VisitReasonOption

logger = logging.getLogger(__name__)

# Reasons that mean nothing on their own. "Something else" without a
# description gives reception no idea what the customer wants.
REASONS_NEEDING_DESCRIPTION = frozenset({VisitReason.OTHER})

REFERENCE_PREFIX = "J-"
REFERENCE_DIGITS = 5


class JobService:
    """Creating, finding and cancelling jobs."""

    def __init__(
        self,
        *,
        jobs: JobRepository,
        customers: CustomerRepository,
        vehicles: VehicleRepository,
        settings: Settings,
    ) -> None:
        self._jobs = jobs
        self._customers = customers
        self._vehicles = vehicles
        self._region = settings.default_region

    @staticmethod
    def visit_reasons() -> list[VisitReasonOption]:
        """Return the selectable reasons, in the order a customer should see them."""
        return [
            VisitReasonOption(
                value=reason,
                label=label,
                requires_description=reason in REASONS_NEEDING_DESCRIPTION,
            )
            for reason, label in VISIT_REASON_LABELS.items()
        ]

    async def create(
        self,
        payload: JobCreate,
        *,
        source: JobSource,
        created_by: User | None = None,
    ) -> Job:
        """Book a vehicle in.

        Raises:
            NotFoundError: If the customer or vehicle does not exist.
            ConflictError: If either is archived, the vehicle belongs to
                somebody else, or the vehicle is already booked in.
            ValidationError: If the reason needs a description and none was given.
        """
        self._require_description_when_needed(payload.visit_reason, payload.description)

        customer = await self._customers.get(payload.customer_id)
        if customer is None:
            msg = f"Customer {payload.customer_id} does not exist"
            raise NotFoundError(msg, details={"customer_id": str(payload.customer_id)})
        if not customer.is_active:
            msg = f"{customer.full_name} is archived — restore them first"
            raise ConflictError(msg, details={"customer_id": str(customer.id)})

        vehicle = await self._vehicles.get_with_customer(payload.vehicle_id)
        if vehicle is None:
            msg = f"Vehicle {payload.vehicle_id} does not exist"
            raise NotFoundError(msg, details={"vehicle_id": str(payload.vehicle_id)})
        if not vehicle.is_active:
            msg = f"{vehicle.registration} is archived — restore it first"
            raise ConflictError(msg, details={"vehicle_id": str(vehicle.id)})

        if vehicle.customer_id != customer.id:
            # Silent mismatch is the expensive failure: the work happens, and
            # the wrong person is called about it at handover.
            msg = (
                f"{vehicle.registration} belongs to {vehicle.customer.full_name}, "
                f"not {customer.full_name}"
            )
            raise ConflictError(
                msg,
                details={
                    "vehicle_id": str(vehicle.id),
                    "owner_id": str(vehicle.customer_id),
                },
            )

        await self._require_not_already_open(vehicle.id)

        number = await self._jobs.next_reference_number()
        job = Job(
            reference_number=number,
            reference=f"{REFERENCE_PREFIX}{number:0{REFERENCE_DIGITS}d}",
            customer_id=customer.id,
            vehicle_id=vehicle.id,
            visit_reason=payload.visit_reason,
            description=payload.description,
            status=JobStatus.REQUESTED,
            source=source,
            created_by_user_id=created_by.id if created_by else None,
        )
        await self._jobs.add(job)
        logger.info(
            "Job created",
            extra={"job_id": str(job.id), "reference": job.reference, "source": source.value},
        )
        return await self.get(job.id)

    async def get(self, job_id: uuid.UUID) -> Job:
        """Return a job with its relations loaded.

        Raises:
            NotFoundError: If no such job exists.
        """
        job = await self._jobs.get_loaded(job_id)
        if job is None:
            msg = f"Job {job_id} does not exist"
            raise NotFoundError(msg)
        return job

    async def get_by_reference(self, reference: str) -> Job:
        """Return a job by its human-readable reference.

        Raises:
            NotFoundError: If no such job exists.
        """
        job = await self._jobs.get_by_reference(reference)
        if job is None:
            msg = f"No job with reference {reference}"
            raise NotFoundError(msg, details={"reference": reference})
        return job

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
        """Return one page of jobs, optionally filtered."""
        return await self._jobs.search(
            term=term,
            statuses=statuses,
            customer_id=customer_id,
            vehicle_id=vehicle_id,
            limit=limit,
            offset=offset,
        )

    async def cancel(self, job_id: uuid.UUID, *, reason: str | None = None) -> Job:
        """Withdraw a job.

        The only status change Milestone 5 implements besides creation.
        Accepting, assigning and completing arrive with the screens that do
        them, in Milestones 6 to 9.

        Raises:
            NotFoundError: If no such job exists.
            ConflictError: If the job has already been delivered or cancelled.
        """
        job = await self.get(job_id)

        if job.status is JobStatus.CANCELLED:
            msg = f"{job.reference} is already cancelled"
            raise ConflictError(msg, details={"job_id": str(job_id)})
        if job.status is JobStatus.DELIVERED:
            # Cancelling finished work would rewrite history rather than
            # withdraw a request.
            msg = f"{job.reference} has already been delivered and cannot be cancelled"
            raise ConflictError(msg, details={"job_id": str(job_id)})

        job.status = JobStatus.CANCELLED
        job.cancellation_reason = " ".join(reason.split()) if reason else None
        await self._jobs.save(job)
        logger.info("Job cancelled", extra={"job_id": str(job_id), "reference": job.reference})
        return await self.get(job_id)

    # --- Internals -------------------------------------------------------

    @staticmethod
    def _require_description_when_needed(reason: VisitReason, description: str | None) -> None:
        """Reject a reason that says nothing without supporting text."""
        if reason in REASONS_NEEDING_DESCRIPTION and not description:
            msg = "Please describe what you need doing"
            raise ValidationError(msg, details={"visit_reason": reason.value})

    async def _require_not_already_open(self, vehicle_id: uuid.UUID) -> None:
        """Reject a second live job for a vehicle already booked in.

        A car cannot be in the workshop twice at once, and two open jobs for
        one plate means two people tracking the same repair.
        """
        open_statuses = [
            JobStatus.REQUESTED,
            JobStatus.ACCEPTED,
            JobStatus.IN_PROGRESS,
            JobStatus.READY,
        ]
        existing, _ = await self._jobs.search(
            vehicle_id=vehicle_id, statuses=open_statuses, limit=1
        )
        if existing:
            open_job = existing[0]
            msg = f"{open_job.reference} is already open for this vehicle"
            raise ConflictError(
                msg,
                details={"job_id": str(open_job.id), "reference": open_job.reference},
            )
