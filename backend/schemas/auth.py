"""Authentication request and response schemas."""

from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field

from backend.schemas.user import UserRead


class LoginRequest(BaseModel):
    """Credentials submitted at sign-in."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TokenPair(BaseModel):
    """The tokens returned by login and refresh.

    ``expires_in`` is seconds until the access token expires, letting a client
    schedule a refresh instead of waiting for a 401.
    """

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Seconds until the access token expires.")


class LoginResponse(TokenPair):
    """Login returns the tokens plus the user, saving the client a round trip."""

    user: UserRead


class RefreshRequest(BaseModel):
    """Payload for exchanging a refresh token."""

    refresh_token: str = Field(min_length=1)


class LogoutRequest(RefreshRequest):
    """Payload for revoking a refresh token."""
