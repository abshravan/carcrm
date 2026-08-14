"""Kiosk endpoints.

Two clearly separated groups:

* ``/kiosk/devices/*`` — owner-only terminal management, behind staff auth.
* everything else — the walk-up flow, behind a device token.

They are in one module because they are one feature, but no route mixes the
two credentials.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response, status

from backend.api.deps import CurrentKiosk, KioskServiceDep, OwnerOnly, SettingsDep
from backend.schemas.common import ErrorResponse, Page, PageMeta
from backend.schemas.customer import CustomerRead
from backend.schemas.job import JobCreated, KioskJobCreate, VisitReasonOption
from backend.schemas.kiosk import (
    KioskCustomerCreate,
    KioskDeviceCreate,
    KioskDeviceEnrolled,
    KioskDeviceRead,
    KioskLookupRequest,
    KioskLookupResponse,
    KioskVehicleCreate,
    KioskVehicleSummary,
)
from backend.schemas.vehicle import VehicleRead

router = APIRouter(prefix="/kiosk", tags=["kiosk"])

Responses = dict[int | str, dict[str, Any]]

UNAUTHORISED: Responses = {status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse}}
FORBIDDEN: Responses = {status.HTTP_403_FORBIDDEN: {"model": ErrorResponse}}
NOT_FOUND: Responses = {status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}}
CONFLICT: Responses = {status.HTTP_409_CONFLICT: {"model": ErrorResponse}}
RATE_LIMITED: Responses = {status.HTTP_429_TOO_MANY_REQUESTS: {"model": ErrorResponse}}


# --- Terminal management (owner only) ------------------------------------


@router.post(
    "/devices",
    response_model=KioskDeviceEnrolled,
    status_code=status.HTTP_201_CREATED,
    summary="Enrol a kiosk terminal",
    description=(
        "Owner only. Returns the device token **once** — it is stored hashed "
        "and cannot be recovered. Configure the terminal with it immediately."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN},
)
async def enrol_device(
    payload: KioskDeviceCreate,
    service: KioskServiceDep,
    response: Response,
    _: OwnerOnly,
) -> KioskDeviceEnrolled:
    """Enrol a terminal and reveal its token."""
    device, token = await service.enrol(payload)
    response.headers["Location"] = f"/api/v1/kiosk/devices/{device.id}"
    return KioskDeviceEnrolled(**KioskDeviceRead.model_validate(device).model_dump(), token=token)


@router.get(
    "/devices",
    response_model=Page[KioskDeviceRead],
    summary="List kiosk terminals",
    description="Owner only. Tokens are never included.",
    responses={**UNAUTHORISED, **FORBIDDEN},
)
async def list_devices(
    service: KioskServiceDep,
    _: OwnerOnly,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[KioskDeviceRead]:
    """Return a page of enrolled terminals."""
    devices, total = await service.list_devices(limit=limit, offset=offset)
    return Page[KioskDeviceRead](
        items=[KioskDeviceRead.model_validate(device) for device in devices],
        meta=PageMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/devices/{device_id}/revoke",
    response_model=KioskDeviceRead,
    summary="Revoke a kiosk terminal",
    description=(
        "Owner only. Takes effect on the terminal's next request — a device "
        "token is checked every time, so there is no session to expire."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND},
)
async def revoke_device(
    device_id: uuid.UUID, service: KioskServiceDep, _: OwnerOnly
) -> KioskDeviceRead:
    """Revoke a terminal."""
    device = await service.set_device_active(device_id, active=False)
    return KioskDeviceRead.model_validate(device)


@router.post(
    "/devices/{device_id}/restore",
    response_model=KioskDeviceRead,
    summary="Restore a revoked terminal",
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND},
)
async def restore_device(
    device_id: uuid.UUID, service: KioskServiceDep, _: OwnerOnly
) -> KioskDeviceRead:
    """Restore a revoked terminal."""
    device = await service.set_device_active(device_id, active=True)
    return KioskDeviceRead.model_validate(device)


# --- The walk-up flow (device token) --------------------------------------


@router.get(
    "/me",
    response_model=KioskDeviceRead,
    summary="Identify this terminal",
    description="Confirms the device token is valid. Used by the kiosk on start-up.",
    responses=UNAUTHORISED,
)
async def kiosk_me(device: CurrentKiosk) -> KioskDeviceRead:
    """Return the calling terminal."""
    return KioskDeviceRead.model_validate(device)


@router.post(
    "/lookup",
    response_model=KioskLookupResponse,
    summary="Have we met before?",
    description=(
        "Looks a customer up by the phone number typed at the terminal. An "
        "unknown number is a normal answer, not an error. Returns only a first "
        "name and the customer's vehicles — rate-limited per device."
    ),
    responses={**UNAUTHORISED, **RATE_LIMITED, 422: {"model": ErrorResponse}},
)
async def kiosk_lookup(
    payload: KioskLookupRequest, device: CurrentKiosk, service: KioskServiceDep
) -> KioskLookupResponse:
    """Look up a customer by phone number."""
    return await service.lookup(device, payload.phone)


@router.post(
    "/customers",
    response_model=CustomerRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register yourself at the terminal",
    description=(
        "Creates a customer from the kiosk. Subject to the same normalisation "
        "and duplicate rules as a registration typed by reception."
    ),
    responses={**UNAUTHORISED, **CONFLICT, 422: {"model": ErrorResponse}},
)
async def kiosk_register_customer(
    payload: KioskCustomerCreate,
    device: CurrentKiosk,  # noqa: ARG001 - presence is the authorisation
    service: KioskServiceDep,
    settings: SettingsDep,
) -> CustomerRead:
    """Register a walk-up customer."""
    customer = await service.register_customer(payload)
    return CustomerRead.from_model(customer, region=settings.default_region)


@router.post(
    "/vehicles",
    response_model=VehicleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a vehicle at the terminal",
    description="Fewer fields than the staff form: a plate, a make and a model.",
    responses={**UNAUTHORISED, **NOT_FOUND, **CONFLICT, 422: {"model": ErrorResponse}},
)
async def kiosk_add_vehicle(
    payload: KioskVehicleCreate,
    device: CurrentKiosk,  # noqa: ARG001 - presence is the authorisation
    service: KioskServiceDep,
    settings: SettingsDep,
) -> VehicleRead:
    """Add a vehicle for a customer at the terminal."""
    vehicle = await service.add_vehicle(payload)
    return VehicleRead.from_model(vehicle, region=settings.default_region)


@router.get(
    "/customers/{customer_id}/vehicles",
    response_model=list[KioskVehicleSummary],
    summary="List a customer's vehicles",
    description="The kiosk's own view: registration and description only.",
    responses=UNAUTHORISED,
)
async def kiosk_customer_vehicles(
    customer_id: uuid.UUID,
    device: CurrentKiosk,  # noqa: ARG001 - presence is the authorisation
    service: KioskServiceDep,
) -> list[KioskVehicleSummary]:
    """Return the vehicles the kiosk should offer for this customer."""
    return await service.vehicles_for(customer_id)


@router.get(
    "/visit-reasons",
    response_model=list[VisitReasonOption],
    summary="Reasons a customer can choose",
    description="Served from the API so the kiosk wording cannot drift from the staff screens.",
    responses=UNAUTHORISED,
)
async def kiosk_visit_reasons(
    device: CurrentKiosk,  # noqa: ARG001 - presence is the authorisation
    service: KioskServiceDep,
) -> list[VisitReasonOption]:
    """Return the selectable visit reasons."""
    return service.visit_reasons()


@router.post(
    "/jobs",
    response_model=JobCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Request a job at the terminal",
    description=(
        "Books the chosen vehicle in. The customer is taken from the vehicle, "
        "so a terminal cannot book a car in against somebody else."
    ),
    responses={**UNAUTHORISED, **NOT_FOUND, **CONFLICT, 422: {"model": ErrorResponse}},
)
async def kiosk_request_job(
    payload: KioskJobCreate,
    device: CurrentKiosk,  # noqa: ARG001 - presence is the authorisation
    service: KioskServiceDep,
    settings: SettingsDep,
) -> JobCreated:
    """Create a job request from the kiosk."""
    job, token = await service.request_job(payload)
    return JobCreated.from_created(job, token, region=settings.default_region)
