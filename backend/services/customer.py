"""Customer business rules.

The rule that matters here is identity: one person, one record, found by phone
number however they type it. Everything else is bookkeeping.
"""

from __future__ import annotations

import logging
import uuid

from backend.core.config import Settings
from backend.core.exceptions import ConflictError, NotFoundError
from backend.core.phone import normalise_phone
from backend.models.customer import Customer
from backend.repositories.customer import CustomerRepository
from backend.schemas.customer import CustomerCreate, CustomerUpdate

logger = logging.getLogger(__name__)


class CustomerService:
    """Registration, lookup and editing of customer records."""

    def __init__(self, *, customers: CustomerRepository, settings: Settings) -> None:
        self._customers = customers
        self._region = settings.default_phone_region

    async def create(self, payload: CustomerCreate) -> Customer:
        """Register a customer.

        Raises:
            ValidationError: If the phone number cannot be parsed.
            ConflictError: If the number already belongs to a customer.
        """
        phone = normalise_phone(payload.phone, region=self._region)

        existing = await self._customers.get_by_phone(phone)
        if existing is not None:
            # Reception needs the existing record's identity to act on this:
            # the usual next step is "open that customer", not "try again".
            msg = f"{existing.full_name} is already registered with this phone number"
            raise ConflictError(
                msg,
                details={"phone": phone, "customer_id": str(existing.id)},
            )

        customer = Customer(
            full_name=payload.full_name,
            phone=phone,
            email=payload.email,
            notes=payload.notes,
            is_active=True,
        )
        await self._customers.add(customer)
        logger.info("Registered customer", extra={"customer_id": str(customer.id)})
        return customer

    async def get(self, customer_id: uuid.UUID) -> Customer:
        """Return a customer by ID.

        Raises:
            NotFoundError: If no such customer exists.
        """
        customer = await self._customers.get(customer_id)
        if customer is None:
            msg = f"Customer {customer_id} does not exist"
            raise NotFoundError(msg)
        return customer

    async def find_by_phone(self, raw_phone: str) -> Customer | None:
        """Return the customer holding ``raw_phone``, or ``None``.

        This is the kiosk's "have we met before?" question, so an unknown
        number is an ordinary answer rather than an error.

        Raises:
            ValidationError: If the number cannot be parsed.
        """
        phone = normalise_phone(raw_phone, region=self._region)
        return await self._customers.get_by_phone(phone)

    async def search(
        self,
        *,
        term: str | None = None,
        include_archived: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Customer], int]:
        """Return one page of customers, optionally filtered by ``term``."""
        return await self._customers.search(
            term=term,
            include_archived=include_archived,
            limit=limit,
            offset=offset,
        )

    async def update(self, customer_id: uuid.UUID, payload: CustomerUpdate) -> Customer:
        """Apply a partial update.

        Only fields present in the request are touched, so a client sending
        ``{"notes": null}`` clears the notes while one omitting the key leaves
        them alone.

        Raises:
            NotFoundError: If no such customer exists.
            ValidationError: If a supplied phone number cannot be parsed.
            ConflictError: If the new number belongs to another customer.
        """
        customer = await self.get(customer_id)
        changes = payload.model_dump(exclude_unset=True)

        if "phone" in changes and changes["phone"] is not None:
            phone = normalise_phone(changes["phone"], region=self._region)
            if await self._customers.phone_exists(phone, exclude_id=customer.id):
                msg = "Another customer is already registered with this phone number"
                raise ConflictError(msg, details={"phone": phone})
            changes["phone"] = phone

        for field, value in changes.items():
            setattr(customer, field, value)

        await self._customers.save(customer)
        logger.info("Updated customer", extra={"customer_id": str(customer_id)})
        return customer

    async def set_active(self, customer_id: uuid.UUID, *, active: bool) -> Customer:
        """Archive or restore a customer.

        Archiving rather than deleting: Milestone 5 hangs jobs off this row,
        and a receptionist tidying the list must not take their history with
        it.

        Raises:
            NotFoundError: If no such customer exists.
        """
        customer = await self.get(customer_id)
        customer.is_active = active
        await self._customers.save(customer)
        logger.info("Set customer active=%s", active, extra={"customer_id": str(customer_id)})
        return customer
