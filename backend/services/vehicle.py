"""Vehicle business rules.

Two rules carry the weight: a plate identifies exactly one vehicle, and a
vehicle always belongs to a real, active customer.
"""

from __future__ import annotations

import logging
import uuid

from backend.core.config import Settings
from backend.core.exceptions import ConflictError, NotFoundError
from backend.core.registration import normalise_registration, normalise_vin
from backend.models.vehicle import Vehicle
from backend.repositories.customer import CustomerRepository
from backend.repositories.vehicle import VehicleRepository
from backend.schemas.vehicle import VehicleCreate, VehicleUpdate

logger = logging.getLogger(__name__)


class VehicleService:
    """Registration, lookup and editing of vehicle records."""

    def __init__(
        self,
        *,
        vehicles: VehicleRepository,
        customers: CustomerRepository,
        settings: Settings,
    ) -> None:
        self._vehicles = vehicles
        self._customers = customers
        self._region = settings.default_region

    async def create(self, payload: VehicleCreate) -> Vehicle:
        """Register a vehicle against a customer.

        Raises:
            ValidationError: If the plate or VIN cannot be normalised.
            NotFoundError: If the customer does not exist.
            ConflictError: If the customer is archived, or the plate or VIN
                already belongs to another vehicle.
        """
        registration = normalise_registration(payload.registration)
        vin = normalise_vin(payload.vin)

        await self._require_active_customer(payload.customer_id)
        await self._require_free_registration(registration)
        if vin:
            await self._require_free_vin(vin)

        vehicle = Vehicle(
            registration=registration,
            vin=vin,
            customer_id=payload.customer_id,
            make=payload.make,
            model=payload.model,
            colour=payload.colour,
            year=payload.year,
            notes=payload.notes,
            is_active=True,
        )
        await self._vehicles.add(vehicle)
        logger.info(
            "Registered vehicle",
            extra={"vehicle_id": str(vehicle.id), "customer_id": str(payload.customer_id)},
        )
        # Reload through the eager-loading path so the caller can serialise the
        # owner without tripping the lazy="raise" guard.
        return await self._get_loaded(vehicle.id)

    async def get(self, vehicle_id: uuid.UUID) -> Vehicle:
        """Return a vehicle with its owner loaded.

        Raises:
            NotFoundError: If no such vehicle exists.
        """
        return await self._get_loaded(vehicle_id)

    async def find_by_registration(self, raw_registration: str) -> Vehicle | None:
        """Return the vehicle holding this plate, or ``None``.

        The kiosk's "is this car known to us?" question, so an unrecognised
        plate is an ordinary answer rather than an error.

        Raises:
            ValidationError: If the plate cannot be normalised.
        """
        registration = normalise_registration(raw_registration)
        return await self._vehicles.get_by_registration(registration)

    async def search(
        self,
        *,
        term: str | None = None,
        customer_id: uuid.UUID | None = None,
        include_archived: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Vehicle], int]:
        """Return one page of vehicles, optionally filtered."""
        return await self._vehicles.search(
            term=term,
            customer_id=customer_id,
            include_archived=include_archived,
            limit=limit,
            offset=offset,
        )

    async def update(self, vehicle_id: uuid.UUID, payload: VehicleUpdate) -> Vehicle:
        """Apply a partial update, including transfer to another customer.

        Raises:
            NotFoundError: If the vehicle or the new customer does not exist.
            ValidationError: If a supplied plate or VIN cannot be normalised.
            ConflictError: If the plate or VIN belongs to another vehicle, or
                the new customer is archived.
        """
        vehicle = await self._get_loaded(vehicle_id)
        changes = payload.model_dump(exclude_unset=True)

        if changes.get("registration") is not None:
            registration = normalise_registration(changes["registration"])
            await self._require_free_registration(registration, exclude_id=vehicle.id)
            changes["registration"] = registration

        if "vin" in changes:
            vin = normalise_vin(changes["vin"])
            if vin:
                await self._require_free_vin(vin, exclude_id=vehicle.id)
            changes["vin"] = vin

        if changes.get("customer_id") is not None:
            await self._require_active_customer(changes["customer_id"])

        for field, value in changes.items():
            setattr(vehicle, field, value)

        await self._vehicles.save(vehicle)
        logger.info("Updated vehicle", extra={"vehicle_id": str(vehicle_id)})
        return await self._get_loaded(vehicle_id)

    async def set_active(self, vehicle_id: uuid.UUID, *, active: bool) -> Vehicle:
        """Archive or restore a vehicle.

        Archived rather than deleted, for the same reason as customers:
        Milestone 5 hangs jobs off this row.

        Raises:
            NotFoundError: If no such vehicle exists.
        """
        vehicle = await self._get_loaded(vehicle_id)
        vehicle.is_active = active
        await self._vehicles.save(vehicle)
        logger.info("Set vehicle active=%s", active, extra={"vehicle_id": str(vehicle_id)})
        return await self._get_loaded(vehicle_id)

    # --- Internals -------------------------------------------------------

    async def _get_loaded(self, vehicle_id: uuid.UUID) -> Vehicle:
        """Return a vehicle with its owner eager-loaded, or raise."""
        vehicle = await self._vehicles.get_with_customer(vehicle_id)
        if vehicle is None:
            msg = f"Vehicle {vehicle_id} does not exist"
            raise NotFoundError(msg)
        return vehicle

    async def _require_active_customer(self, customer_id: uuid.UUID) -> None:
        """Ensure the owner exists and can still have vehicles booked in."""
        customer = await self._customers.get(customer_id)
        if customer is None:
            msg = f"Customer {customer_id} does not exist"
            raise NotFoundError(msg, details={"customer_id": str(customer_id)})
        if not customer.is_active:
            # Archiving is how reception retires a record; adding vehicles to
            # one would quietly resurrect it in every downstream screen.
            msg = f"{customer.full_name} is archived — restore them first"
            raise ConflictError(msg, details={"customer_id": str(customer_id)})

    async def _require_free_registration(
        self, registration: str, *, exclude_id: uuid.UUID | None = None
    ) -> None:
        """Ensure no other vehicle already holds this plate."""
        existing = await self._vehicles.get_by_registration(registration)
        if existing is None or existing.id == exclude_id:
            return
        # Name the current keeper: reception's next step is to open that record.
        msg = (
            f"{registration} is already registered to "
            f"{existing.customer.full_name}'s {existing.make} {existing.model}"
        )
        raise ConflictError(
            msg,
            details={"registration": registration, "vehicle_id": str(existing.id)},
        )

    async def _require_free_vin(self, vin: str, *, exclude_id: uuid.UUID | None = None) -> None:
        """Ensure no other vehicle already holds this VIN."""
        if await self._vehicles.vin_exists(vin, exclude_id=exclude_id):
            msg = "Another vehicle is already recorded with this VIN"
            raise ConflictError(msg, details={"vin": vin})
