"""Customer request and response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from backend.core.phone import format_for_display

if TYPE_CHECKING:
    from backend.models.customer import Customer

NAME_MAX_LENGTH = 120
NOTES_MAX_LENGTH = 2000


class CustomerRead(BaseModel):
    """A customer as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    phone: str = Field(description="Canonical E.164 form, e.g. +447712345678.")
    phone_display: str = Field(description="Human-readable rendering for the UI.")
    email: EmailStr | None
    notes: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, customer: Customer, *, region: str) -> CustomerRead:
        """Build a response from a ``Customer``, deriving the display number.

        ``phone_display`` is computed rather than stored: it depends on the
        deployment's region setting, and a second stored column would be one
        more thing to keep in step with ``phone``.
        """
        return cls(
            id=customer.id,
            full_name=customer.full_name,
            phone=customer.phone,
            phone_display=format_for_display(customer.phone, region=region),
            email=customer.email,
            notes=customer.notes,
            is_active=customer.is_active,
            created_at=customer.created_at,
            updated_at=customer.updated_at,
        )


class CustomerCreate(BaseModel):
    """Payload for registering a customer.

    ``phone`` is accepted in any common format and normalised by the service;
    validating the format here would duplicate libphonenumber badly.
    """

    full_name: str = Field(min_length=1, max_length=NAME_MAX_LENGTH)
    phone: str = Field(min_length=1, max_length=32)
    email: EmailStr | None = None
    notes: str | None = Field(default=None, max_length=NOTES_MAX_LENGTH)

    @field_validator("full_name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        """Collapse the whitespace a touchscreen keyboard tends to add."""
        cleaned = " ".join(value.split())
        if not cleaned:
            msg = "full_name cannot be blank"
            raise ValueError(msg)
        return cleaned

    @field_validator("notes")
    @classmethod
    def _blank_notes_become_null(cls, value: str | None) -> str | None:
        """Store an empty notes field as NULL rather than an empty string."""
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class CustomerUpdate(BaseModel):
    """Payload for editing a customer.

    Every field is optional: a PATCH sends only what changed. ``None`` for
    ``email`` or ``notes`` clears the field, which is why they are not simply
    omitted-means-clear.
    """

    full_name: str | None = Field(default=None, min_length=1, max_length=NAME_MAX_LENGTH)
    phone: str | None = Field(default=None, min_length=1, max_length=32)
    email: EmailStr | None = None
    notes: str | None = Field(default=None, max_length=NOTES_MAX_LENGTH)

    @field_validator("full_name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        """Collapse whitespace, rejecting a name that is only whitespace."""
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if not cleaned:
            msg = "full_name cannot be blank"
            raise ValueError(msg)
        return cleaned
