"""Job endpoints.

Read is open to any signed-in staff member — a technician needs to see what is
booked in. Creating and cancelling is reception, advisors and owners.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response, status

from backend.api.deps import CurrentUser, JobServiceDep, ReceptionOrAbove, SettingsDep
from backend.models.job import JobSource, JobStatus
from backend.schemas.common import ErrorResponse, Page, PageMeta
from backend.schemas.job import (
    JobAccept,
    JobCancel,
    JobCreate,
    JobEstimateUpdate,
    JobRead,
    JobSummary,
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
    "",
    response_model=Page[JobRead],
    summary="List and search jobs",
    description=(
        "Any signed-in staff member. `search` matches the job reference, the "
        "plate or the customer's name. `status` may be repeated."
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
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[JobRead]:
    """Return a page of jobs, newest first."""
    jobs, total = await service.search(
        term=search,
        statuses=status_filter,
        customer_id=customer_id,
        vehicle_id=vehicle_id,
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
    response_model=JobRead,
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
) -> JobRead:
    """Create a job request."""
    job = await service.create(payload, source=JobSource.RECEPTION, created_by=user)
    response.headers["Location"] = f"/api/v1/jobs/{job.id}"
    return JobRead.from_model(job, region=settings.default_region)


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
    _: ReceptionOrAbove,
) -> JobRead:
    """Cancel a job."""
    job = await service.cancel(job_id, reason=payload.reason)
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
