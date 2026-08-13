"""Kiosk request and response schemas.

The kiosk surface is deliberately narrow. It returns the least a walk-up
customer needs to recognise themselves and pick their car, and nothing more:
no email, no notes, no other customers' data, no record identifiers beyond the
ones the flow must carry.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.customer import NAME_MAX_LENGTH
from backend.schemas.vehicle import MAKE_MAX_LENGTH, MAX_YEAR, MIN_YEAR, MODEL_MAX_LENGTH


class KioskDeviceRead(BaseModel):
    """A kiosk terminal, as shown to an owner managing them."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    location: str | None
    is_active: bool
    last_seen_at: datetime | None
    created_at: datetime


class KioskDeviceCreate(BaseModel):
    """Payload for enrolling a terminal."""

    name: str = Field(min_length=1, max_length=80)
    location: str | None = Field(default=None, max_length=120)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        """Reject a name that is only whitespace."""
        cleaned = " ".join(value.split())
        if not cleaned:
            msg = "name cannot be blank"
            raise ValueError(msg)
        return cleaned


class KioskDeviceEnrolled(KioskDeviceRead):
    """The enrolment response, carrying the plaintext token exactly once."""

    token: str = Field(
        description=(
            "Shown once and never recoverable. Configure the terminal with it "
            "now; a lost token means re-enrolling the device."
        )
    )


class KioskVehicleSummary(BaseModel):
    """A vehicle as the customer sees it on the kiosk."""

    id: uuid.UUID
    registration_display: str
    description: str = Field(description="Make and model, e.g. 'Ford Focus'.")


class KioskLookupRequest(BaseModel):
    """The phone number typed at the terminal."""

    phone: str = Field(min_length=1, max_length=32)


class KioskLookupResponse(BaseModel):
    """The answer to "have we met before?".

    An unknown number is a normal answer, not an error — it is how a new
    customer starts. ``first_name`` rather than the full name: enough to greet
    someone and for them to recognise themselves, less to disclose to whoever
    is standing at the terminal.
    """

    known: bool
    customer_id: uuid.UUID | None = None
    first_name: str | None = None
    vehicles: list[KioskVehicleSummary] = Field(default_factory=list)


class KioskCustomerCreate(BaseModel):
    """Payload for a new customer registering themselves."""

    phone: str = Field(min_length=1, max_length=32)
    full_name: str = Field(min_length=1, max_length=NAME_MAX_LENGTH)

    @field_validator("full_name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        """Collapse the whitespace an on-screen keyboard tends to add."""
        cleaned = " ".join(value.split())
        if not cleaned:
            msg = "full_name cannot be blank"
            raise ValueError(msg)
        return cleaned


class KioskVehicleCreate(BaseModel):
    """Payload for a customer adding a vehicle at the terminal.

    Fewer fields than the staff form on purpose: a customer at a touchscreen
    should type a plate and two words, not fill in a VIN and a colour.
    """

    customer_id: uuid.UUID
    registration: str = Field(min_length=1, max_length=20)
    make: str = Field(min_length=1, max_length=MAKE_MAX_LENGTH)
    model: str = Field(min_length=1, max_length=MODEL_MAX_LENGTH)
    year: int | None = Field(default=None, ge=MIN_YEAR, le=MAX_YEAR)
