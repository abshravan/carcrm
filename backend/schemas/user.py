"""User request and response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from backend.models.user import UserRole

# Argon2 has no input limit, but an unbounded password field is a cheap denial
# of service — hashing a megabyte of text is expensive by design.
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128


class UserRead(BaseModel):
    """A user as returned by the API.

    Note what is absent: ``hashed_password`` has no field here, so it cannot be
    leaked by adding a route that returns a ``User``.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    role: UserRole
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class UserCreate(BaseModel):
    """Payload for creating a staff account."""

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)
    role: UserRole

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, value: str) -> str:
        """Store addresses lowercased so uniqueness is case-insensitive."""
        return value.strip().lower()

    @field_validator("full_name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        """Trim incidental whitespace from touchscreen input."""
        stripped = value.strip()
        if not stripped:
            msg = "full_name cannot be blank"
            raise ValueError(msg)
        return stripped


class PasswordChange(BaseModel):
    """Payload for a user changing their own password."""

    current_password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)
