"""Customer endpoints.

Read access is open to any signed-in staff member — a technician needs the
customer's name on the job sheet. Write access is limited to reception,
advisors and owners: technicians have no reason to edit customer records, and
the narrower grant is the safer default.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response, status

from backend.api.deps import (
    CurrentUser,
    CustomerServiceDep,
    ReceptionOrAbove,
    SettingsDep,
)
from backend.core.exceptions import NotFoundError
from backend.schemas.common import ErrorResponse, Page, PageMeta
from backend.schemas.customer import CustomerCreate, CustomerRead, CustomerUpdate

router = APIRouter(prefix="/customers", tags=["customers"])

Responses = dict[int | str, dict[str, Any]]

UNAUTHORISED: Responses = {status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse}}
FORBIDDEN: Responses = {status.HTTP_403_FORBIDDEN: {"model": ErrorResponse}}
NOT_FOUND: Responses = {status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}}
CONFLICT: Responses = {status.HTTP_409_CONFLICT: {"model": ErrorResponse}}


@router.get(
    "",
    response_model=Page[CustomerRead],
    summary="List and search customers",
    description=(
        "Any signed-in staff member. `search` matches part of a name, email, "
        "or phone number. Archived customers are excluded unless requested."
    ),
    responses=UNAUTHORISED,
)
async def list_customers(
    service: CustomerServiceDep,
    settings: SettingsDep,
    _: CurrentUser,
    search: Annotated[
        str | None, Query(max_length=120, description="Name, email or phone fragment.")
    ] = None,
    include_archived: Annotated[bool, Query(description="Include archived records.")] = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[CustomerRead]:
    """Return a page of customers."""
    customers, total = await service.search(
        term=search, include_archived=include_archived, limit=limit, offset=offset
    )
    return Page[CustomerRead](
        items=[
            CustomerRead.from_model(customer, region=settings.default_phone_region)
            for customer in customers
        ],
        meta=PageMeta(total=total, limit=limit, offset=offset),
    )


@router.get(
    "/by-phone",
    response_model=CustomerRead,
    summary="Look up a customer by phone number",
    description=(
        "The kiosk's 'have we met before?' check. Accepts any common format "
        "and normalises before matching. Returns 404 when the number is new."
    ),
    responses={**UNAUTHORISED, **NOT_FOUND, 422: {"model": ErrorResponse}},
)
async def get_customer_by_phone(
    service: CustomerServiceDep,
    settings: SettingsDep,
    _: CurrentUser,
    phone: Annotated[str, Query(min_length=1, max_length=32, description="Any format.")],
) -> CustomerRead:
    """Return the customer holding ``phone``."""
    customer = await service.find_by_phone(phone)
    if customer is None:
        msg = "No customer is registered with that phone number"
        raise NotFoundError(msg, details={"phone": phone})
    return CustomerRead.from_model(customer, region=settings.default_phone_region)


@router.get(
    "/{customer_id}",
    response_model=CustomerRead,
    summary="Get one customer",
    responses={**UNAUTHORISED, **NOT_FOUND},
)
async def get_customer(
    customer_id: uuid.UUID,
    service: CustomerServiceDep,
    settings: SettingsDep,
    _: CurrentUser,
) -> CustomerRead:
    """Return a single customer."""
    customer = await service.get(customer_id)
    return CustomerRead.from_model(customer, region=settings.default_phone_region)


@router.post(
    "",
    response_model=CustomerRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a customer",
    description="Reception, advisors and owners. Rejects a duplicate phone number.",
    responses={**UNAUTHORISED, **FORBIDDEN, **CONFLICT, 422: {"model": ErrorResponse}},
)
async def create_customer(
    payload: CustomerCreate,
    service: CustomerServiceDep,
    settings: SettingsDep,
    response: Response,
    _: ReceptionOrAbove,
) -> CustomerRead:
    """Register a new customer."""
    customer = await service.create(payload)
    response.headers["Location"] = f"/api/v1/customers/{customer.id}"
    return CustomerRead.from_model(customer, region=settings.default_phone_region)


@router.patch(
    "/{customer_id}",
    response_model=CustomerRead,
    summary="Edit a customer",
    description=(
        "Reception, advisors and owners. Partial update: only fields present "
        "in the body are changed."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
async def update_customer(
    customer_id: uuid.UUID,
    payload: CustomerUpdate,
    service: CustomerServiceDep,
    settings: SettingsDep,
    _: ReceptionOrAbove,
) -> CustomerRead:
    """Apply a partial update to a customer."""
    customer = await service.update(customer_id, payload)
    return CustomerRead.from_model(customer, region=settings.default_phone_region)


@router.post(
    "/{customer_id}/archive",
    response_model=CustomerRead,
    summary="Archive a customer",
    description=(
        "Reception, advisors and owners. Hides the record from the default "
        "list without deleting it — history is retained for future jobs."
    ),
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND},
)
async def archive_customer(
    customer_id: uuid.UUID,
    service: CustomerServiceDep,
    settings: SettingsDep,
    _: ReceptionOrAbove,
) -> CustomerRead:
    """Archive a customer."""
    customer = await service.set_active(customer_id, active=False)
    return CustomerRead.from_model(customer, region=settings.default_phone_region)


@router.post(
    "/{customer_id}/restore",
    response_model=CustomerRead,
    summary="Restore an archived customer",
    responses={**UNAUTHORISED, **FORBIDDEN, **NOT_FOUND},
)
async def restore_customer(
    customer_id: uuid.UUID,
    service: CustomerServiceDep,
    settings: SettingsDep,
    _: ReceptionOrAbove,
) -> CustomerRead:
    """Restore an archived customer."""
    customer = await service.set_active(customer_id, active=True)
    return CustomerRead.from_model(customer, region=settings.default_phone_region)
