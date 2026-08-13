"""Data access for customers."""

from __future__ import annotations

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.customer import Customer
from backend.repositories.base import BaseRepository


class CustomerRepository(BaseRepository[Customer]):
    """Queries over the ``customers`` table."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Customer)

    async def get_by_phone(self, phone_e164: str) -> Customer | None:
        """Return the customer with this number, or ``None``.

        Takes an already-normalised E.164 string: normalisation is the
        service's job, and doing it here would hide a policy decision inside
        the data layer.
        """
        stmt = select(Customer).where(Customer.phone == phone_e164)
        return (await self._session.scalars(stmt)).first()

    async def phone_exists(self, phone_e164: str, *, exclude_id: object = None) -> bool:
        """Return ``True`` when another customer already holds this number.

        Args:
            phone_e164: The normalised number to check.
            exclude_id: A customer to ignore, so an edit that leaves the phone
                unchanged does not conflict with itself.
        """
        stmt = select(func.count()).select_from(Customer).where(Customer.phone == phone_e164)
        if exclude_id is not None:
            stmt = stmt.where(Customer.id != exclude_id)
        return bool(await self._session.scalar(stmt))

    async def search(
        self,
        *,
        term: str | None = None,
        include_archived: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Customer], int]:
        """Return one page of customers matching ``term``, plus the total.

        The term matches the start of a name (index-friendly), anywhere in a
        name (for surnames), or any part of the phone number — reception
        usually has a fragment of one or the other, not an exact value.
        """
        stmt = select(Customer)
        count_stmt = select(func.count()).select_from(Customer)

        if not include_archived:
            stmt = stmt.where(Customer.is_active.is_(True))
            count_stmt = count_stmt.where(Customer.is_active.is_(True))

        if term:
            condition = self._match(term)
            stmt = stmt.where(condition)
            count_stmt = count_stmt.where(condition)

        stmt = stmt.order_by(Customer.full_name).limit(limit).offset(offset)
        records = list((await self._session.scalars(stmt)).all())
        total = (await self._session.scalar(count_stmt)) or 0
        return records, total

    @staticmethod
    def _match(term: str) -> ColumnElement[bool]:
        """Build the search predicate for ``term``."""
        pattern = f"%{term.strip().lower()}%"
        # Digits only, so "0771 234" finds a number stored as "+447712345678".
        digits = "".join(character for character in term if character.isdigit())

        conditions = [func.lower(Customer.full_name).like(pattern)]
        if digits:
            conditions.append(Customer.phone.like(f"%{digits}%"))
        else:
            conditions.append(func.lower(Customer.email).like(pattern))
        return or_(*conditions)
