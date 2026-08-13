"""Vehicle request and response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.core.registration import format_registration_for_display

if TYPE_CHECKING:
    from backend.models.vehicle import Vehicle

MAKE_MAX_LENGTH = 60
MODEL_MAX_LENGTH = 60
COLOUR_MAX_LENGTH = 40
NOTES_MAX_LENGTH = 2000

# The Benz Patent-Motorwagen, and enough headroom that a model year ahead of
# the calendar year is not rejected in December.
MIN_YEAR = 1885
MAX_YEAR = 2100


class VehicleOwner(BaseModel):
    """The owning customer, summarised.

    Embedded so a vehicle list is useful on its own — the reception screen
    shows the driver's name beside the plate without a second request per row.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    phone: str
    is_active: bool


class VehicleRead(BaseModel):
    """A vehicle as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    registration: str = Field(description="Canonical plate: uppercase, no spacing.")
    registration_display: str = Field(description="Conventionally spaced for the region.")
    vin: str | None
    make: str
    model: str
    colour: str | None
    year: int | None
    notes: str | None
    is_active: bool
    customer: VehicleOwner
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, vehicle: Vehicle, *, region: str) -> VehicleRead:
        """Build a response from a ``Vehicle`` and its eager-loaded owner.

        Requires ``vehicle.customer`` to be loaded; the relationship is
        ``lazy="raise"``, so a caller that forgot gets a clear error here
        rather than a confusing failure during serialisation.
        """
        return cls(
            id=vehicle.id,
            registration=vehicle.registration,
            registration_display=format_registration_for_display(
                vehicle.registration, region=region
            ),
            vin=vehicle.vin,
            make=vehicle.make,
            model=vehicle.model,
            colour=vehicle.colour,
            year=vehicle.year,
            notes=vehicle.notes,
            is_active=vehicle.is_active,
            customer=VehicleOwner.model_validate(vehicle.customer),
            created_at=vehicle.created_at,
            updated_at=vehicle.updated_at,
        )


def _clean(value: str | None) -> str | None:
    """Collapse whitespace, mapping an empty result to ``None``."""
    if value is None:
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


class VehicleCreate(BaseModel):
    """Payload for registering a vehicle.

    ``registration`` is accepted in any spacing and normalised by the service.
    """

    registration: str = Field(min_length=1, max_length=20)
    customer_id: uuid.UUID
    make: str = Field(min_length=1, max_length=MAKE_MAX_LENGTH)
    model: str = Field(min_length=1, max_length=MODEL_MAX_LENGTH)
    vin: str | None = Field(default=None, max_length=25)
    colour: str | None = Field(default=None, max_length=COLOUR_MAX_LENGTH)
    year: int | None = Field(default=None, ge=MIN_YEAR, le=MAX_YEAR)
    notes: str | None = Field(default=None, max_length=NOTES_MAX_LENGTH)

    @field_validator("make", "model")
    @classmethod
    def _require_text(cls, value: str) -> str:
        """Reject a field that is only whitespace."""
        cleaned = _clean(value)
        if cleaned is None:
            msg = "This field cannot be blank"
            raise ValueError(msg)
        return cleaned

    @field_validator("colour", "notes")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        """Store a blank optional field as NULL."""
        return _clean(value)


class VehicleUpdate(BaseModel):
    """Payload for editing a vehicle.

    Every field is optional. ``customer_id`` is included because vehicles are
    sold: transferring one keeps its identity and service history rather than
    forcing a re-registration.
    """

    registration: str | None = Field(default=None, min_length=1, max_length=20)
    customer_id: uuid.UUID | None = None
    make: str | None = Field(default=None, min_length=1, max_length=MAKE_MAX_LENGTH)
    model: str | None = Field(default=None, min_length=1, max_length=MODEL_MAX_LENGTH)
    vin: str | None = Field(default=None, max_length=25)
    colour: str | None = Field(default=None, max_length=COLOUR_MAX_LENGTH)
    year: int | None = Field(default=None, ge=MIN_YEAR, le=MAX_YEAR)
    notes: str | None = Field(default=None, max_length=NOTES_MAX_LENGTH)

    @field_validator("make", "model")
    @classmethod
    def _require_text(cls, value: str | None) -> str | None:
        """Reject a supplied field that is only whitespace."""
        if value is None:
            return None
        cleaned = _clean(value)
        if cleaned is None:
            msg = "This field cannot be blank"
            raise ValueError(msg)
        return cleaned

    @field_validator("colour", "notes")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        """Store a blank optional field as NULL."""
        return _clean(value)
