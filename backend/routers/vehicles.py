"""Vehicle endpoints.

Same access split as customers: any signed-in staff member may read — a
technician needs to know which car is on the ramp — while reception, advisors
and owners may write.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response, status

from backend.api.deps import (
    CurrentUser,
    ReceptionOrAbove,
    SettingsDep,
    VehicleServiceDep,
)
from backend.core.exceptions import NotFoundError
from backend.schemas.common import ErrorResponse, Page, PageMeta
from backend.schemas.vehicle import VehicleCreate, VehicleRead, VehicleUpdate

router = APIRouter(prefix="/vehicles", tags=["vehicles"])

Responses = dict[int | str, dict[str, Any]]

UNAUTHORISED: Responses = {status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse}}
FORBIDDEN: Responses = {status.HTTP_403_FORBIDDEN: {"model": ErrorResponse}}
NOT_FOUND: Responses = {status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}}
CONFLICT: Responses = {status.HTTP_409_CONFLICT: {"model": ErrorResponse}}
UNPROCESSABLE: Responses = {422: {"model": ErrorResponse}}


@router.get(
    "",
    response_model=Page[VehicleRead],
    summary="List and search vehicles",
    description=(
        "Any signed-in staff member. `search` matches the plate, make, model "
        "or the owner's name. Filter to one owner with `customer_id`."
    ),
    responses=UNAUTHORISED,
)
async def list_vehicles(
    service: VehicleServiceDep,
    settings: SettingsDep,
    _: CurrentUser,
    search: Annotated[
        str | None, Query(max_length=120, description="Plate, make, model or owner name.")
    ] = None,
    customer_id: Annotated[uuid.UUID | None, Query(description="Filter to one owner.")] = None,
    include_archived: Annotated[bool, Query(description="Include archived vehicles.")] = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[VehicleRead]:
    """Return a page of vehicles."""
    vehicles, total = await service.search(
        term=search,
        customer_id=customer_id,
        include_archived=include_archived,
        limit=limit,
        offset=offset,
    )
    return Page[VehicleRead](
        items=[VehicleRead.from_model(v, region=settings.default_region) for v in vehicles],
        meta=PageMeta(total=total, limit=limit, offset=offset),
    )


@router.get(
    "/by-registration",
    response_model=VehicleRead,
    summary="Look up a vehicle by plate",
    description=(
        "The kiosk's 'is this car known to us?' check. Accepts any spacing "
        "and normalises before matching. Returns 404 for an unknown plate."
    ),
    responses={**UNAUTHORISED, **NOT_FOUND, **UNPROCESSABLE},
)
async def get_vehicle_by_registration(
    service: VehicleServiceDep,
    settings: SettingsDep,
    _: CurrentUser,
    registration: Annotated[str, Query(min_length=1, max_length=20, description="Any spacing.")],
) -> VehicleRead:
    """Return the vehicle holding ``registration``."""
    vehicle = await service.find_by_registration(registration)
    if vehicle is None:
        msg = "No vehicle is registered with that number plate"
        raise NotFoundError(msg, details={"registration": registration})
    return VehicleRead.from_model(vehicle, region=settings.default_region)


@router.get(
    "/{vehicle_id}",
    response_model=VehicleRead,
    summary="Get one vehicle",
    responses={**UNAUTHORISED, **NOT_FOUND},
)
async def get_vehicle(
    vehicle_id: uuid.UUID,
    service: VehicleServiceDep,
    settings: SettingsDep,
    _: CurrentUser,
) -> VehicleRead:
    """Return a single vehicle."""
    vehicle = await service.get(vehicle_id)
    return VehicleRead.from_model(vehicle, region=settings.default_region)


@router.post(
    "",
    response_model=VehicleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a vehicle",
    description=(
        "Reception, advisors and owners. Rejects a duplicate plate or VIN, and "
        "refuses to attach a vehicle to an archived customer."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT, **UNPROCESSABLE},
)
async def create_vehicle(
    payload: VehicleCreate,
    service: VehicleServiceDep,
    settings: SettingsDep,
    response: Response,
    _: ReceptionOrAbove,
) -> VehicleRead:
    """Register a new vehicle."""
    vehicle = await service.create(payload)
    response.headers["Location"] = f"/api/v1/vehicles/{vehicle.id}"
    return VehicleRead.from_model(vehicle, region=settings.default_region)


@router.patch(
    "/{vehicle_id}",
    response_model=VehicleRead,
    summary="Edit or transfer a vehicle",
    description=(
        "Reception, advisors and owners. Partial update. Changing "
        "`customer_id` transfers the vehicle to a new owner, keeping its "
        "identity and history."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
async def update_vehicle(
    vehicle_id: uuid.UUID,
    payload: VehicleUpdate,
    service: VehicleServiceDep,
    settings: SettingsDep,
    _: ReceptionOrAbove,
) -> VehicleRead:
    """Apply a partial update to a vehicle."""
    vehicle = await service.update(vehicle_id, payload)
    return VehicleRead.from_model(vehicle, region=settings.default_region)


@router.post(
    "/{vehicle_id}/archive",
    response_model=VehicleRead,
    summary="Archive a vehicle",
    description="Hides the vehicle from default lists without deleting its history.",
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND},
)
async def archive_vehicle(
    vehicle_id: uuid.UUID,
    service: VehicleServiceDep,
    settings: SettingsDep,
    _: ReceptionOrAbove,
) -> VehicleRead:
    """Archive a vehicle."""
    vehicle = await service.set_active(vehicle_id, active=False)
    return VehicleRead.from_model(vehicle, region=settings.default_region)


@router.post(
    "/{vehicle_id}/restore",
    response_model=VehicleRead,
    summary="Restore an archived vehicle",
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND},
)
async def restore_vehicle(
    vehicle_id: uuid.UUID,
    service: VehicleServiceDep,
    settings: SettingsDep,
    _: ReceptionOrAbove,
) -> VehicleRead:
    """Restore an archived vehicle."""
    vehicle = await service.set_active(vehicle_id, active=True)
    return VehicleRead.from_model(vehicle, region=settings.default_region)
