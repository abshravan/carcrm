"""Job endpoints.

Read is open to any signed-in staff member — a technician needs to see what is
booked in. Creating and cancelling is reception, advisors and owners.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response, status

from backend.api.deps import (
    AdvisorOrAbove,
    CurrentUser,
    JobServiceDep,
    ReceptionOrAbove,
    SettingsDep,
)
from backend.models.job import JobSource, JobStatus
from backend.schemas.common import ErrorResponse, Page, PageMeta
from backend.schemas.job import (
    JobAccept,
    JobAssign,
    JobAssignmentRead,
    JobCancel,
    JobCreate,
    JobCreated,
    JobEstimateUpdate,
    JobNote,
    JobRead,
    JobStatusEventRead,
    JobSummary,
    JobUnassign,
    TechnicianRead,
    TrackingLink,
    VisitReasonOption,
)

router = APIRouter(prefix="/jobs", tags=["jobs"])

Responses = dict[int | str, dict[str, Any]]

UNAUTHORISED: Responses = {status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse}}
FORBIDDEN: Responses = {status.HTTP_403_FORBIDDEN: {"model": ErrorResponse}}
NOT_FOUND: Responses = {status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}}
CONFLICT: Responses = {status.HTTP_409_CONFLICT: {"model": ErrorResponse}}
UNPROCESSABLE: Responses = {422: {"model": ErrorResponse}}


@router.get(
    "/visit-reasons",
    response_model=list[VisitReasonOption],
    summary="Selectable visit reasons",
    description=(
        "The reasons a vehicle can be booked in, with the wording to display. "
        "Served from the API so the kiosk and the staff screens cannot drift."
    ),
    responses=UNAUTHORISED,
)
async def list_visit_reasons(service: JobServiceDep, _: CurrentUser) -> list[VisitReasonOption]:
    """Return the selectable visit reasons."""
    return service.visit_reasons()


@router.get(
    "/summary",
    response_model=JobSummary,
    summary="Dashboard counts",
    description=(
        "Counts by status, plus what is awaiting reception, what is still open, "
        "and how many open jobs have passed their estimated completion date."
    ),
    responses=UNAUTHORISED,
)
async def job_summary(service: JobServiceDep, _: CurrentUser) -> JobSummary:
    """Return the counts a dashboard opens with."""
    return await service.summary()


@router.get(
    "/technicians",
    response_model=list[TechnicianRead],
    summary="Technicians and their current workload",
    description=(
        "Active technicians, by name, each with the number of assignable jobs "
        "currently on them — what an advisor divides the work by."
    ),
    responses=UNAUTHORISED,
)
async def list_technicians(service: JobServiceDep, _: CurrentUser) -> list[TechnicianRead]:
    """Return the technicians with their workload."""
    return await service.technicians()


@router.get(
    "/mine",
    response_model=Page[JobRead],
    summary="The jobs on my bench",
    description=(
        "Jobs currently assigned to the caller. Defaults to work still to be "
        "done — a car delivered last month is not on anybody's bench, and the "
        "assignment row stays open on a closed job."
    ),
    responses=UNAUTHORISED,
)
async def list_my_jobs(
    service: JobServiceDep,
    settings: SettingsDep,
    user: CurrentUser,
    status_filter: Annotated[
        list[JobStatus] | None, Query(alias="status", description="Repeatable.")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[JobRead]:
    """Return the caller's own assigned jobs."""
    jobs, total = await service.assigned_to(
        user, statuses=status_filter, limit=limit, offset=offset
    )
    return Page[JobRead](
        items=[JobRead.from_model(job, region=settings.default_region) for job in jobs],
        meta=PageMeta(total=total, limit=limit, offset=offset),
    )


@router.get(
    "",
    response_model=Page[JobRead],
    summary="List and search jobs",
    description=(
        "Any signed-in staff member. `search` matches the job reference, the "
        "plate or the customer's name. `status` may be repeated. `assigned=false` "
        "is the workshop queue: work nobody has been put on."
    ),
    responses=UNAUTHORISED,
)
async def list_jobs(
    service: JobServiceDep,
    settings: SettingsDep,
    _: CurrentUser,
    search: Annotated[str | None, Query(max_length=120)] = None,
    status_filter: Annotated[
        list[JobStatus] | None, Query(alias="status", description="Repeatable.")
    ] = None,
    customer_id: Annotated[uuid.UUID | None, Query()] = None,
    vehicle_id: Annotated[uuid.UUID | None, Query()] = None,
    technician_id: Annotated[
        uuid.UUID | None, Query(description="Jobs this technician currently holds.")
    ] = None,
    assigned: Annotated[
        bool | None, Query(description="Whether anybody is currently on the job.")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[JobRead]:
    """Return a page of jobs, newest first."""
    jobs, total = await service.search(
        term=search,
        statuses=status_filter,
        customer_id=customer_id,
        vehicle_id=vehicle_id,
        technician_id=technician_id,
        assigned=assigned,
        limit=limit,
        offset=offset,
    )
    return Page[JobRead](
        items=[JobRead.from_model(job, region=settings.default_region) for job in jobs],
        meta=PageMeta(total=total, limit=limit, offset=offset),
    )


@router.get(
    "/by-reference/{reference}",
    response_model=JobRead,
    summary="Find a job by its reference",
    description="For when someone reads a job number out over the counter.",
    responses={**UNAUTHORISED, **NOT_FOUND},
)
async def get_job_by_reference(
    reference: str, service: JobServiceDep, settings: SettingsDep, _: CurrentUser
) -> JobRead:
    """Return the job with this reference."""
    job = await service.get_by_reference(reference)
    return JobRead.from_model(job, region=settings.default_region)


@router.get(
    "/{job_id}",
    response_model=JobRead,
    summary="Get one job",
    responses={**UNAUTHORISED, **NOT_FOUND},
)
async def get_job(
    job_id: uuid.UUID, service: JobServiceDep, settings: SettingsDep, _: CurrentUser
) -> JobRead:
    """Return a single job."""
    job = await service.get(job_id)
    return JobRead.from_model(job, region=settings.default_region)


@router.post(
    "",
    response_model=JobCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Book a vehicle in",
    description=(
        "Reception, advisors and owners. Rejects a vehicle that belongs to "
        "another customer, an archived customer or vehicle, and a vehicle that "
        "already has an open job."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT, **UNPROCESSABLE},
)
async def create_job(
    payload: JobCreate,
    service: JobServiceDep,
    settings: SettingsDep,
    response: Response,
    user: ReceptionOrAbove,
) -> JobCreated:
    """Create a job request."""
    job = await service.create(payload, source=JobSource.RECEPTION, created_by=user)
    token = await service.mint_tracking_token(job.id)
    response.headers["Location"] = f"/api/v1/jobs/{job.id}"
    return JobCreated.from_created(job, token, region=settings.default_region)


@router.post(
    "/{job_id}/cancel",
    response_model=JobRead,
    summary="Cancel a job",
    description=(
        "Reception, advisors and owners. A delivered job cannot be cancelled — "
        "that would rewrite history rather than withdraw a request."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
async def cancel_job(
    job_id: uuid.UUID,
    payload: JobCancel,
    service: JobServiceDep,
    settings: SettingsDep,
    user: ReceptionOrAbove,
) -> JobRead:
    """Cancel a job."""
    job = await service.cancel(job_id, reason=payload.reason, cancelled_by=user)
    return JobRead.from_model(job, region=settings.default_region)


@router.post(
    "/{job_id}/accept",
    response_model=JobRead,
    summary="Accept a job",
    description=(
        "Reception, advisors and owners. Takes the job out of the queue and "
        "records who is answerable for it. Only a job awaiting reception can "
        "be accepted."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT, **UNPROCESSABLE},
)
async def accept_job(
    job_id: uuid.UUID,
    payload: JobAccept,
    service: JobServiceDep,
    settings: SettingsDep,
    user: ReceptionOrAbove,
) -> JobRead:
    """Accept a job request."""
    job = await service.accept(
        job_id, accepted_by=user, estimated_completion=payload.estimated_completion
    )
    return JobRead.from_model(job, region=settings.default_region)


@router.patch(
    "/{job_id}/estimate",
    response_model=JobRead,
    summary="Set when the vehicle will be ready",
    description=(
        "Reception, advisors and owners. Separate from acceptance because a day "
        "often cannot be promised until the vehicle has been looked at. Send "
        "null to clear it."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT, **UNPROCESSABLE},
)
async def set_job_estimate(
    job_id: uuid.UUID,
    payload: JobEstimateUpdate,
    service: JobServiceDep,
    settings: SettingsDep,
    _: ReceptionOrAbove,
) -> JobRead:
    """Set or clear the estimated completion date."""
    job = await service.set_estimated_completion(
        job_id, estimated_completion=payload.estimated_completion
    )
    return JobRead.from_model(job, region=settings.default_region)


@router.post(
    "/{job_id}/start",
    response_model=JobRead,
    summary="Start work on a job",
    description=(
        "The assigned technician, or an advisor or owner on their behalf. Only "
        "an accepted job with somebody on it can be started — a technician "
        "cannot start work that is on somebody else's bench."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
async def start_job(
    job_id: uuid.UUID,
    service: JobServiceDep,
    settings: SettingsDep,
    user: CurrentUser,
) -> JobRead:
    """Move a job into progress."""
    job = await service.start(job_id, started_by=user)
    return JobRead.from_model(job, region=settings.default_region)


@router.post(
    "/{job_id}/ready",
    response_model=JobRead,
    summary="Mark the work finished",
    description=(
        "The assigned technician, or an advisor or owner. Moves an in-progress "
        "job to ready for collection. Handing the keys over is a separate step "
        "— a vehicle can sit finished for days before anyone comes for it."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
async def mark_job_ready(
    job_id: uuid.UUID,
    payload: JobNote,
    service: JobServiceDep,
    settings: SettingsDep,
    user: CurrentUser,
) -> JobRead:
    """Mark a job ready for collection."""
    job = await service.mark_ready(job_id, finished_by=user, note=payload.note)
    return JobRead.from_model(job, region=settings.default_region)


@router.post(
    "/{job_id}/deliver",
    response_model=JobRead,
    summary="Hand the vehicle back",
    description=(
        "Reception, advisors and owners — whoever is at the counter when the "
        "customer arrives. The end of the job: nothing follows it, and a "
        "delivered job cannot even be cancelled."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
async def deliver_job(
    job_id: uuid.UUID,
    payload: JobNote,
    service: JobServiceDep,
    settings: SettingsDep,
    user: ReceptionOrAbove,
) -> JobRead:
    """Record the handover."""
    job = await service.deliver(job_id, delivered_by=user, note=payload.note)
    return JobRead.from_model(job, region=settings.default_region)


@router.post(
    "/{job_id}/tracking-link",
    response_model=TrackingLink,
    summary="Issue a fresh tracking link",
    description=(
        "Reception, advisors and owners. Only the digest of a token is stored, "
        "so an existing link cannot be looked up — asking for one issues a new "
        "token and **stops the previous link working**. Use it when a customer "
        "has lost theirs, not to read back the one they already have."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND},
)
async def issue_tracking_link(
    job_id: uuid.UUID, service: JobServiceDep, _: ReceptionOrAbove
) -> TrackingLink:
    """Mint a new tracking token for a job."""
    return TrackingLink(token=await service.mint_tracking_token(job_id))


@router.get(
    "/{job_id}/timeline",
    response_model=list[JobStatusEventRead],
    summary="Everything that has happened to this job",
    description=(
        "Every status the job has held, oldest first, with who moved it and "
        "any note they left. Any signed-in staff member."
    ),
    responses={**UNAUTHORISED, **NOT_FOUND},
)
async def job_timeline(
    job_id: uuid.UUID, service: JobServiceDep, _: CurrentUser
) -> list[JobStatusEventRead]:
    """Return a job's status history."""
    events = await service.timeline(job_id)
    return [JobStatusEventRead.from_model(event) for event in events]


@router.get(
    "/{job_id}/assignments",
    response_model=list[JobAssignmentRead],
    summary="Who has worked on this job",
    description=(
        "Every spell of work, oldest first, including the ones that have ended. "
        "Any signed-in staff member."
    ),
    responses={**UNAUTHORISED, **NOT_FOUND},
)
async def list_job_assignments(
    job_id: uuid.UUID, service: JobServiceDep, _: CurrentUser
) -> list[JobAssignmentRead]:
    """Return the assignment history for a job."""
    assignments = await service.assignments(job_id)
    return [JobAssignmentRead.from_model(assignment) for assignment in assignments]


@router.post(
    "/{job_id}/assign",
    response_model=JobRead,
    summary="Put a technician on a job",
    description=(
        "Advisors and owners. Does not start the work — the job stays accepted "
        "until a technician picks it up. Assigning a job that already has "
        "somebody on it is a reassignment, not an error: the previous spell is "
        "closed and the history kept."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT, **UNPROCESSABLE},
)
async def assign_job(
    job_id: uuid.UUID,
    payload: JobAssign,
    service: JobServiceDep,
    settings: SettingsDep,
    user: AdvisorOrAbove,
) -> JobRead:
    """Assign a technician to a job."""
    job = await service.assign(
        job_id,
        technician_id=payload.technician_id,
        assigned_by=user,
        note=payload.note,
    )
    return JobRead.from_model(job, region=settings.default_region)


@router.post(
    "/{job_id}/unassign",
    response_model=JobRead,
    summary="Take the technician off a job",
    description=(
        "Advisors and owners. Returns the job to the workshop queue with nobody "
        "on it. To hand it to somebody else, assign instead — that keeps the "
        "handover as one event rather than two."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
async def unassign_job(
    job_id: uuid.UUID,
    payload: JobUnassign,
    service: JobServiceDep,
    settings: SettingsDep,
    _: AdvisorOrAbove,
) -> JobRead:
    """Remove the current technician from a job."""
    job = await service.unassign(job_id, note=payload.note)
    return JobRead.from_model(job, region=settings.default_region)
