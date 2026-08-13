"""Data access for vehicles.

Every query that returns vehicles eager-loads the owning customer. The
relationship is declared ``lazy="raise"``, so forgetting to do so fails
immediately rather than becoming an N+1 or a ``MissingGreenlet`` during
response serialisation.
"""

from __future__ import annotations

import uuid

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models.customer import Customer
from backend.models.vehicle import Vehicle
from backend.repositories.base import BaseRepository


class VehicleRepository(BaseRepository[Vehicle]):
    """Queries over the ``vehicles`` table."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Vehicle)

    @staticmethod
    def _with_customer(stmt: Select[tuple[Vehicle]]) -> Select[tuple[Vehicle]]:
        """Attach the eager load every vehicle read needs."""
        return stmt.options(selectinload(Vehicle.customer))

    async def get_with_customer(self, vehicle_id: uuid.UUID) -> Vehicle | None:
        """Return a vehicle and its owner, or ``None``."""
        stmt = self._with_customer(select(Vehicle).where(Vehicle.id == vehicle_id))
        return (await self._session.scalars(stmt)).first()

    async def get_by_registration(self, registration: str) -> Vehicle | None:
        """Return the vehicle with this canonical plate, or ``None``.

        Takes an already-normalised plate: normalising here would bury a policy
        decision in the data layer.
        """
        stmt = self._with_customer(select(Vehicle).where(Vehicle.registration == registration))
        return (await self._session.scalars(stmt)).first()

    async def get_by_vin(self, vin: str) -> Vehicle | None:
        """Return the vehicle with this VIN, or ``None``."""
        stmt = self._with_customer(select(Vehicle).where(Vehicle.vin == vin))
        return (await self._session.scalars(stmt)).first()

    async def registration_exists(
        self, registration: str, *, exclude_id: uuid.UUID | None = None
    ) -> bool:
        """Return ``True`` when another vehicle holds this plate."""
        stmt = select(func.count()).select_from(Vehicle).where(Vehicle.registration == registration)
        if exclude_id is not None:
            stmt = stmt.where(Vehicle.id != exclude_id)
        return bool(await self._session.scalar(stmt))

    async def vin_exists(self, vin: str, *, exclude_id: uuid.UUID | None = None) -> bool:
        """Return ``True`` when another vehicle holds this VIN."""
        stmt = select(func.count()).select_from(Vehicle).where(Vehicle.vin == vin)
        if exclude_id is not None:
            stmt = stmt.where(Vehicle.id != exclude_id)
        return bool(await self._session.scalar(stmt))

    async def search(
        self,
        *,
        term: str | None = None,
        customer_id: uuid.UUID | None = None,
        include_archived: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Vehicle], int]:
        """Return one page of vehicles plus the total count.

        ``term`` matches the plate, make, model, or the owner's name — a
        receptionist looking at a car knows the plate; one on the phone knows
        the driver.
        """
        stmt = select(Vehicle).join(Vehicle.customer)
        count_stmt = select(func.count()).select_from(Vehicle).join(Customer)

        if not include_archived:
            stmt = stmt.where(Vehicle.is_active.is_(True))
            count_stmt = count_stmt.where(Vehicle.is_active.is_(True))

        if customer_id is not None:
            stmt = stmt.where(Vehicle.customer_id == customer_id)
            count_stmt = count_stmt.where(Vehicle.customer_id == customer_id)

        if term:
            condition = self._match(term)
            stmt = stmt.where(condition)
            count_stmt = count_stmt.where(condition)

        stmt = self._with_customer(stmt).order_by(Vehicle.registration).limit(limit).offset(offset)
        records = list((await self._session.scalars(stmt)).all())
        total = (await self._session.scalar(count_stmt)) or 0
        return records, total

    @staticmethod
    def _match(term: str) -> ColumnElement[bool]:
        """Build the search predicate for ``term``."""
        pattern = f"%{term.strip().lower()}%"
        # Plates are stored without spacing, so "AB12 CDE" must be compared
        # against "AB12CDE" — strip the separators from the term too.
        plate_fragment = "".join(character for character in term.upper() if character.isalnum())

        return or_(
            Vehicle.registration.like(f"%{plate_fragment}%"),
            func.lower(Vehicle.make).like(pattern),
            func.lower(Vehicle.model).like(pattern),
            func.lower(Customer.full_name).like(pattern),
        )
