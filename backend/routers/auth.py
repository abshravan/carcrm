"""Authentication and account endpoints.

The router maps service outcomes to HTTP. It contains no auth logic itself —
if a rule is being decided here rather than in :mod:`backend.services.auth`,
it is in the wrong place.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, status

from backend.api.deps import AuthServiceDep, CurrentUser, OwnerOnly
from backend.models.user import User, UserRole
from backend.schemas.auth import (
    LoginRequest,
    LoginResponse,
    LogoutRequest,
    RefreshRequest,
    TokenPair,
)
from backend.schemas.common import ErrorResponse, Page, PageMeta
from backend.schemas.user import PasswordChange, UserCreate, UserRead

router = APIRouter(prefix="/auth", tags=["auth"])

# Documented failure responses, shared so every route advertises the same
# envelope. Typed explicitly because FastAPI accepts int-or-str keys.
Responses = dict[int | str, dict[str, Any]]

UNAUTHORISED: Responses = {status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse}}
FORBIDDEN: Responses = {status.HTTP_403_FORBIDDEN: {"model": ErrorResponse}}


@router.post(
    "/login",
    response_model=LoginResponse,
    summary="Sign in",
    description="Exchange staff credentials for an access and refresh token pair.",
    responses={**UNAUTHORISED, status.HTTP_403_FORBIDDEN: {"model": ErrorResponse}},
)
async def login(payload: LoginRequest, auth: AuthServiceDep) -> LoginResponse:
    """Authenticate a staff member."""
    return await auth.login(payload.email, payload.password)


@router.post(
    "/refresh",
    response_model=TokenPair,
    summary="Refresh the access token",
    description=(
        "Exchange a refresh token for a new pair. The presented token is "
        "revoked, so each refresh token is usable exactly once."
    ),
    responses=UNAUTHORISED,
)
async def refresh(payload: RefreshRequest, auth: AuthServiceDep) -> TokenPair:
    """Rotate a refresh token."""
    return await auth.refresh(payload.refresh_token)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Sign out",
    description="Revoke a refresh token. Idempotent — unknown tokens succeed.",
)
async def logout(payload: LogoutRequest, auth: AuthServiceDep) -> None:
    """Revoke the presented refresh token."""
    await auth.logout(payload.refresh_token)


@router.get(
    "/me",
    response_model=UserRead,
    summary="Current user",
    description="Return the account identified by the bearer token.",
    responses=UNAUTHORISED,
)
async def me(current_user: CurrentUser) -> User:
    """Return the authenticated user."""
    return current_user


@router.post(
    "/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change own password",
    description="Change the caller's password. All their sessions are ended.",
    responses=UNAUTHORISED,
)
async def change_password(
    payload: PasswordChange, current_user: CurrentUser, auth: AuthServiceDep
) -> None:
    """Change the authenticated user's password."""
    await auth.change_password(current_user, payload.current_password, payload.new_password)


# --- Owner-only account administration -----------------------------------


@router.post(
    "/users",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a staff account",
    description="Owner only. Creates an account for a member of workshop staff.",
    responses={**UNAUTHORISED, **FORBIDDEN, status.HTTP_409_CONFLICT: {"model": ErrorResponse}},
)
async def create_user(payload: UserCreate, auth: AuthServiceDep, _: OwnerOnly) -> User:
    """Create a staff account."""
    return await auth.create_user(payload)


@router.get(
    "/users",
    response_model=Page[UserRead],
    summary="List staff accounts",
    description="Owner only. Supports filtering by role and offset pagination.",
    responses={**UNAUTHORISED, **FORBIDDEN},
)
async def list_users(
    auth: AuthServiceDep,
    _: OwnerOnly,
    role: Annotated[UserRole | None, Query(description="Filter to a single role.")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[UserRead]:
    """Return a page of staff accounts."""
    users, total = await auth.list_users(role=role, limit=limit, offset=offset)
    return Page[UserRead](
        items=[UserRead.model_validate(user) for user in users],
        meta=PageMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/users/{user_id}/deactivate",
    response_model=UserRead,
    summary="Deactivate a staff account",
    description="Owner only. Blocks sign-in and ends the user's active sessions.",
    responses={**UNAUTHORISED, **FORBIDDEN, status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def deactivate_user(user_id: uuid.UUID, auth: AuthServiceDep, _: OwnerOnly) -> User:
    """Deactivate an account."""
    return await auth.set_active(user_id, active=False)


@router.post(
    "/users/{user_id}/activate",
    response_model=UserRead,
    summary="Reactivate a staff account",
    description="Owner only. Restores sign-in for a deactivated account.",
    responses={**UNAUTHORISED, **FORBIDDEN, status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def activate_user(user_id: uuid.UUID, auth: AuthServiceDep, _: OwnerOnly) -> User:
    """Reactivate an account."""
    return await auth.set_active(user_id, active=True)
