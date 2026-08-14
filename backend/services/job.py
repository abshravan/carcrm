"""Job business rules.

Three rules carry the weight:

* a job's vehicle must belong to its customer — booking a car in against the
  wrong person is the kind of error that surfaces weeks later, at handover;
* both must be active, because a job is live work and archiving is how staff
  retire a record;
* "something else" needs the customer to say what.

Status changes all go through one guard reading the transition table in the
model, so each milestone adds a step without adding a new way to get the
lifecycle wrong.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime

from backend.core.config import Settings
from backend.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from backend.core.tracking_token import generate_tracking_token, hash_tracking_token
from backend.models.job import (
    ALLOWED_TRANSITIONS,
    ASSIGNABLE_STATUSES,
    OPEN_STATUSES,
    Job,
    JobSource,
    JobStatus,
    VisitReason,
)
from backend.models.job_assignment import JobAssignment
from backend.models.job_status_event import JobStatusEvent
from backend.models.user import User, UserRole
from backend.repositories.customer import CustomerRepository
from backend.repositories.job import JobRepository
from backend.repositories.job_assignment import JobAssignmentRepository
from backend.repositories.job_status_event import JobStatusEventRepository
from backend.repositories.user import UserRepository
from backend.repositories.vehicle import VehicleRepository
from backend.schemas.job import (
    JOB_STATUS_LABELS,
    VISIT_REASON_LABELS,
    JobCreate,
    JobStatusCount,
    JobSummary,
    TechnicianRead,
    VisitReasonOption,
)

logger = logging.getLogger(__name__)

# Reasons that mean nothing on their own. "Something else" without a
# description gives reception no idea what the customer wants.
REASONS_NEEDING_DESCRIPTION = frozenset({VisitReason.OTHER})

REFERENCE_PREFIX = "J-"
REFERENCE_DIGITS = 5


class JobService:
    """Creating, finding, accepting and cancelling jobs."""

    def __init__(
        self,
        *,
        jobs: JobRepository,
        customers: CustomerRepository,
        vehicles: VehicleRepository,
        assignments: JobAssignmentRepository,
        events: JobStatusEventRepository,
        users: UserRepository,
        settings: Settings,
    ) -> None:
        self._jobs = jobs
        self._customers = customers
        self._vehicles = vehicles
        self._assignments = assignments
        self._events = events
        self._users = users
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
        # The timeline starts here, with no "from": a job that has just been
        # created came from nowhere, and inventing a previous status would read
        # as though something preceded the customer walking in.
        await self._record(job, from_status=None, to=JobStatus.REQUESTED, by=created_by)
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
        technician_id: uuid.UUID | None = None,
        assigned: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        """Return one page of jobs, optionally filtered."""
        return await self._jobs.search(
            term=term,
            statuses=statuses,
            customer_id=customer_id,
            vehicle_id=vehicle_id,
            technician_id=technician_id,
            assigned=assigned,
            limit=limit,
            offset=offset,
        )

    async def cancel(
        self, job_id: uuid.UUID, *, reason: str | None = None, cancelled_by: User | None = None
    ) -> Job:
        """Withdraw a job.

        Reachable from any live status, including one already being worked on —
        a customer can change their mind after the wing is off.

        Raises:
            NotFoundError: If no such job exists.
            ConflictError: If the job has already been delivered or cancelled.
        """
        job = await self.get(job_id)
        tidied = " ".join(reason.split()) if reason else None

        await self._move(job, to=JobStatus.CANCELLED, by=cancelled_by, note=tidied)
        job.cancellation_reason = tidied
        await self._jobs.save(job)

        logger.info("Job cancelled", extra={"job_id": str(job_id), "reference": job.reference})
        return await self.get(job_id)

    async def accept(
        self,
        job_id: uuid.UUID,
        *,
        accepted_by: User,
        estimated_completion: date | None = None,
    ) -> Job:
        """Take a job in.

        Reception's first action on a request: it moves the job out of the
        queue and records who is answerable for it.

        Raises:
            NotFoundError: If no such job exists.
            ConflictError: If the job is not awaiting reception.
            ValidationError: If the estimated completion date is in the past.
        """
        job = await self.get(job_id)
        if estimated_completion is not None:
            self._require_future_date(estimated_completion)

        moved_at = await self._move(job, to=JobStatus.ACCEPTED, by=accepted_by)
        job.accepted_at = moved_at
        job.accepted_by_user_id = accepted_by.id
        if estimated_completion is not None:
            job.estimated_completion = estimated_completion

        await self._jobs.save(job)
        logger.info(
            "Job accepted",
            extra={"job_id": str(job_id), "reference": job.reference},
        )
        return await self.get(job_id)

    async def set_estimated_completion(
        self, job_id: uuid.UUID, *, estimated_completion: date | None
    ) -> Job:
        """Set or clear when the customer can expect the vehicle back.

        Separate from acceptance because reception frequently cannot promise a
        day until the vehicle has been looked at, and a promise made late is
        better than one invented early.

        Raises:
            NotFoundError: If no such job exists.
            ConflictError: If the job is already closed.
            ValidationError: If the date is in the past.
        """
        job = await self.get(job_id)

        if job.status not in OPEN_STATUSES:
            msg = f"{job.reference} is closed — its estimate cannot be changed"
            raise ConflictError(msg, details={"job_id": str(job_id)})

        if estimated_completion is not None:
            self._require_future_date(estimated_completion)

        job.estimated_completion = estimated_completion
        await self._jobs.save(job)
        logger.info("Job estimate updated", extra={"job_id": str(job_id)})
        return await self.get(job_id)

    async def summary(self, *, today: date | None = None) -> JobSummary:
        """Return the counts a dashboard opens with."""
        counts = await self._jobs.count_by_status()
        overdue = await self._jobs.count_overdue(today=today or datetime.now(UTC).date())
        _, unassigned = await self._jobs.search(
            statuses=sorted(ASSIGNABLE_STATUSES), assigned=False, limit=1
        )

        return JobSummary(
            counts=[
                JobStatusCount(status=status, label=JOB_STATUS_LABELS[status], count=count)
                for status, count in counts.items()
            ],
            awaiting_reception=counts[JobStatus.REQUESTED],
            open_total=sum(counts[status] for status in OPEN_STATUSES),
            overdue=overdue,
            unassigned=unassigned,
            ready_for_collection=counts[JobStatus.READY],
        )

    # --- Customer tracking -----------------------------------------------

    async def mint_tracking_token(self, job_id: uuid.UUID) -> str:
        """Issue a fresh tracking token for a job and return the plaintext.

        This is the only moment the plaintext exists — only its digest is
        stored. So there is no "show me the link again": asking for it means
        issuing a new one, and the previous link stops working. That is the
        cost of not keeping a recoverable secret, and it is the right side of
        the trade for a URL that needs no password.

        Raises:
            NotFoundError: If no such job exists.
        """
        job = await self.get(job_id)
        token = generate_tracking_token()
        job.tracking_token_hash = hash_tracking_token(token)
        await self._jobs.save(job)
        logger.info(
            "Tracking link issued",
            extra={"job_id": str(job_id), "reference": job.reference},
        )
        return token

    async def find_by_tracking_token(self, token: str) -> Job:
        """Return the job a tracking token belongs to.

        Looked up by digest, so the plaintext is never compared against a
        stored value and the query is a single indexed hit rather than a scan.

        Raises:
            NotFoundError: If the token matches nothing. Deliberately the same
                error a made-up token gets — the page must not distinguish
                "wrong token" from "job deleted", which would turn it into an
                oracle for whether a link ever existed.
        """
        job = await self._jobs.get_by_tracking_hash(hash_tracking_token(token))
        if job is None:
            msg = "That tracking link is not valid"
            raise NotFoundError(msg)
        return job

    # --- Work ------------------------------------------------------------

    async def start(self, job_id: uuid.UUID, *, started_by: User) -> Job:
        """Mark a job as being worked on.

        The transition assignment deliberately did *not* make. A job becomes
        ``in_progress`` when somebody picks up a spanner, not when their name
        goes on a list — otherwise a customer is told work has begun because an
        advisor tidied the board on Friday afternoon.

        Somebody must already be on the job. Starting unassigned work would
        produce a car in progress that no screen can attribute to anybody, and
        the workshop dashboard would show it as waiting to be given out while
        it was already in bits.

        Raises:
            NotFoundError: If no such job exists.
            ConflictError: If the job is not accepted, or nobody is on it.
            PermissionDeniedError: If a technician tries to start somebody
                else's job.
        """
        job = await self.get(job_id)
        self._require_transition(job, JobStatus.IN_PROGRESS)

        assignment = await self._assignments.active_for_job(job_id)
        if assignment is None:
            msg = f"Nobody is on {job.reference} yet"
            raise ConflictError(msg, details={"job_id": str(job_id)})

        self._require_may_work_on(job, assignment, started_by)

        job.started_at = await self._move(job, to=JobStatus.IN_PROGRESS, by=started_by)
        await self._jobs.save(job)
        logger.info(
            "Job started",
            extra={
                "job_id": str(job_id),
                "reference": job.reference,
                "technician_id": str(assignment.technician_id),
            },
        )
        return await self.get(job_id)

    async def mark_ready(
        self, job_id: uuid.UUID, *, finished_by: User, note: str | None = None
    ) -> Job:
        """Record that the work is done and the vehicle can be collected.

        The technician's last action on a job. Handing the keys over is
        reception's, and a separate step: a car can sit finished for days
        before anybody comes for it, and telling a customer it was "delivered"
        the moment the polish went on would be a lie they would find out about
        in the car park.

        Raises:
            NotFoundError: If no such job exists.
            ConflictError: If the job is not in progress.
            PermissionDeniedError: If a technician tries to finish somebody
                else's job.
        """
        job = await self.get(job_id)
        self._require_transition(job, JobStatus.READY)

        assignment = await self._assignments.active_for_job(job_id)
        if assignment is not None:
            # Only checkable when somebody is on it. A job whose technician was
            # taken off mid-repair is still in progress and still has to be
            # finishable, by whoever picks it up.
            self._require_may_work_on(job, assignment, finished_by)

        job.ready_at = await self._move(job, to=JobStatus.READY, by=finished_by, note=note)
        await self._jobs.save(job)

        logger.info("Job ready", extra={"job_id": str(job_id), "reference": job.reference})
        return await self.get(job_id)

    async def deliver(
        self, job_id: uuid.UUID, *, delivered_by: User, note: str | None = None
    ) -> Job:
        """Record that the customer has taken the vehicle away.

        The end of the job. Nothing follows it — a delivered job cannot even be
        cancelled, because that would rewrite history rather than withdraw a
        request.

        Raises:
            NotFoundError: If no such job exists.
            ConflictError: If the job is not ready for collection.
        """
        job = await self.get(job_id)

        job.delivered_at = await self._move(job, to=JobStatus.DELIVERED, by=delivered_by, note=note)
        await self._jobs.save(job)

        logger.info("Job delivered", extra={"job_id": str(job_id), "reference": job.reference})
        return await self.get(job_id)

    async def timeline(self, job_id: uuid.UUID) -> list[JobStatusEvent]:
        """Return every status this job has held, oldest first.

        Raises:
            NotFoundError: If no such job exists.
        """
        await self.get(job_id)
        return await self._events.timeline_for_job(job_id)

    async def assigned_to(
        self,
        user: User,
        *,
        statuses: list[JobStatus] | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        """Return the jobs currently on this person's bench.

        Defaults to the assignable statuses rather than everything: a
        technician's screen is a list of work to do, and a car delivered last
        month is not work to do. The assignment row stays open on a closed job
        — nobody unassigns a car that has been driven away — so without this
        filter the list would only ever grow.
        """
        return await self._jobs.search(
            technician_id=user.id,
            statuses=statuses if statuses is not None else sorted(ASSIGNABLE_STATUSES),
            limit=limit,
            offset=offset,
        )

    @staticmethod
    def _require_may_work_on(job: Job, assignment: JobAssignment, user: User) -> None:
        """Reject anyone who has no business starting this particular job.

        Two ways to qualify: be the technician it is on, or run the workshop.
        Advisors and owners are unrestricted because they legitimately press
        this on a technician's behalf — somebody with their hands full of
        filler is not going to stop and find a tablet.

        Reception is not on that list, for the same reason it cannot assign:
        taking a vehicle in and putting work in hand are different decisions.

        This cannot be a route guard. It is authorisation about *this row*, and
        the route cannot know who is on the job without loading it.
        """
        if user.role in {UserRole.ADVISOR, UserRole.OWNER}:
            return
        if user.role is UserRole.TECHNICIAN and assignment.technician_id == user.id:
            return

        msg = (
            f"{job.reference} is not on your bench"
            if user.role is UserRole.TECHNICIAN
            else f"Your role does not permit starting work on {job.reference}"
        )
        raise PermissionDeniedError(
            msg,
            details={"job_id": str(job.id), "assigned_to": str(assignment.technician_id)},
        )

    # --- Assignment ------------------------------------------------------

    async def technicians(self) -> list[TechnicianRead]:
        """Return the active technicians with how much work each is holding.

        The workload is what an advisor is actually deciding on, so it is
        returned with the list rather than left to the caller to count.
        """
        people = await self._assignments.list_technicians()
        counts = await self._assignments.active_counts_by_technician()
        return [
            TechnicianRead(
                id=person.id,
                full_name=person.full_name,
                email=person.email,
                active_jobs=counts.get(person.id, 0),
            )
            for person in people
        ]

    async def assignments(self, job_id: uuid.UUID) -> list[JobAssignment]:
        """Return every spell of work on a job, oldest first.

        Raises:
            NotFoundError: If no such job exists.
        """
        await self.get(job_id)
        return await self._assignments.history_for_job(job_id)

    async def assign(
        self,
        job_id: uuid.UUID,
        *,
        technician_id: uuid.UUID,
        assigned_by: User,
        note: str | None = None,
    ) -> Job:
        """Put a technician on a job.

        Assigning does **not** start the work: a job stays ``accepted`` until
        somebody actually picks up a spanner, which is Milestone 8's business.
        Conflating the two would mark a car as being worked on because it was
        put on a list on Friday afternoon.

        Reassignment is not an error — people go off sick and paint jobs move
        around. The previous technician's spell is closed and a new one opened,
        so the history survives.

        Raises:
            NotFoundError: If the job or the technician does not exist.
            ConflictError: If the job is not in a state anybody can work on,
                the technician is not a technician, their account is inactive,
                or they are already on this job.
        """
        job = await self.get(job_id)
        self._require_assignable(job)

        technician = await self._users.get(technician_id)
        if technician is None:
            msg = f"User {technician_id} does not exist"
            raise NotFoundError(msg, details={"technician_id": str(technician_id)})
        if technician.role is not UserRole.TECHNICIAN:
            # Not merely tidiness: Milestone 8's screen is reached by role, so
            # an advisor "assigned" a job would never be shown it.
            # Phrased without an article on the role: "a advisor" and "an
            # owner" cannot both come out of one f-string, and the role name is
            # the part worth reading anyway.
            msg = (
                f"{technician.full_name} is not a technician — "
                f"their role is {technician.role.value}"
            )
            raise ConflictError(
                msg,
                details={"technician_id": str(technician_id), "role": technician.role.value},
            )
        if not technician.is_active:
            msg = f"{technician.full_name}'s account is deactivated"
            raise ConflictError(msg, details={"technician_id": str(technician_id)})

        current = await self._assignments.active_for_job(job_id)
        if current is not None:
            if current.technician_id == technician_id:
                msg = f"{technician.full_name} is already on {job.reference}"
                raise ConflictError(
                    msg,
                    details={"job_id": str(job_id), "technician_id": str(technician_id)},
                )
            await self._close(current, note=note)

        await self._assignments.add(
            JobAssignment(
                job_id=job_id,
                technician_id=technician_id,
                assigned_by_user_id=assigned_by.id,
                assigned_at=datetime.now(UTC),
                note=note,
            )
        )
        logger.info(
            "Job assigned",
            extra={
                "job_id": str(job_id),
                "reference": job.reference,
                "technician_id": str(technician_id),
                "reassignment": current is not None,
            },
        )
        return await self.get(job_id)

    async def unassign(self, job_id: uuid.UUID, *, note: str | None = None) -> Job:
        """Take the current technician off a job, leaving nobody on it.

        Distinct from reassigning: the job goes back to the workshop queue.

        Raises:
            NotFoundError: If no such job exists.
            ConflictError: If nobody is on the job.
        """
        job = await self.get(job_id)

        current = await self._assignments.active_for_job(job_id)
        if current is None:
            msg = f"Nobody is on {job.reference}"
            raise ConflictError(msg, details={"job_id": str(job_id)})

        await self._close(current, note=note)
        logger.info(
            "Job unassigned",
            extra={"job_id": str(job_id), "reference": job.reference},
        )
        return await self.get(job_id)

    async def _close(self, assignment: JobAssignment, *, note: str | None) -> None:
        """End a spell of work now.

        The note is appended rather than replaced: what an advisor wrote when
        putting somebody on a job is not superseded by why they came off it.
        """
        assignment.unassigned_at = datetime.now(UTC)
        if note:
            assignment.note = f"{assignment.note} · {note}" if assignment.note else note
        await self._assignments.save(assignment)

    @staticmethod
    def _require_assignable(job: Job) -> None:
        """Reject a job nobody could usefully be put on."""
        if job.status in ASSIGNABLE_STATUSES:
            return

        if job.status is JobStatus.REQUESTED:
            msg = f"{job.reference} has not been accepted yet"
        else:
            msg = (
                f"{job.reference} is {JOB_STATUS_LABELS[job.status].lower()} — "
                "there is no work left to give anybody"
            )
        raise ConflictError(msg, details={"job_id": str(job.id), "status": job.status.value})

    # --- Internals -------------------------------------------------------

    async def _move(
        self,
        job: Job,
        *,
        to: JobStatus,
        by: User | None,
        note: str | None = None,
    ) -> datetime:
        """Change a job's status, guarding the transition and logging it.

        The only place ``job.status`` is ever assigned. That is the point: a
        status change and its timeline entry are one operation, so no future
        milestone can add a transition and forget the history — the way to move
        a job is this method, and this method always records.

        Returns:
            The moment the change happened, so the caller can stamp the
            matching column on the job with exactly the same value rather than
            a second, slightly later ``now()``.
        """
        self._require_transition(job, to)

        occurred_at = datetime.now(UTC)
        previous = job.status
        job.status = to
        await self._record(job, from_status=previous, to=to, by=by, note=note, at=occurred_at)
        return occurred_at

    async def _record(
        self,
        job: Job,
        *,
        from_status: JobStatus | None,
        to: JobStatus,
        by: User | None,
        note: str | None = None,
        at: datetime | None = None,
    ) -> None:
        """Append one entry to a job's timeline."""
        await self._events.add(
            JobStatusEvent(
                job_id=job.id,
                from_status=from_status,
                to_status=to,
                changed_by_user_id=by.id if by else None,
                note=note,
                occurred_at=at or datetime.now(UTC),
            )
        )

    @staticmethod
    def _require_transition(job: Job, to: JobStatus) -> None:
        """Reject a status change the lifecycle does not allow.

        One guard for every transition, reading from the table in the model, so
        Milestones 7 to 9 add steps without adding new ways to get this wrong.
        """
        if to in ALLOWED_TRANSITIONS[job.status]:
            return

        if job.status is to:
            msg = f"{job.reference} is already {JOB_STATUS_LABELS[to].lower()}"
        else:
            msg = (
                f"{job.reference} is {JOB_STATUS_LABELS[job.status].lower()} and "
                f"cannot become {JOB_STATUS_LABELS[to].lower()}"
            )
        raise ConflictError(
            msg,
            details={
                "job_id": str(job.id),
                "status": job.status.value,
                "attempted": to.value,
            },
        )

    @staticmethod
    def _require_future_date(when: date) -> None:
        """Reject an estimated completion date that has already passed."""
        today = datetime.now(UTC).date()
        if when < today:
            msg = "The estimated completion date cannot be in the past"
            raise ValidationError(msg, details={"estimated_completion": when.isoformat()})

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
        existing, _ = await self._jobs.search(
            vehicle_id=vehicle_id, statuses=sorted(OPEN_STATUSES), limit=1
        )
        if existing:
            open_job = existing[0]
            msg = f"{open_job.reference} is already open for this vehicle"
            raise ConflictError(
                msg,
                details={"job_id": str(open_job.id), "reference": open_job.reference},
            )
