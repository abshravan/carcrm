"""Customer model.

Customers do not sign in. They walk up to a kiosk and are identified by phone
number, which is why ``phone`` carries the unique index and not ``email`` — a
household may share one email address, and many customers give none at all.

Nothing here concerns authentication. Should Milestone 4 need to verify a
customer by SMS code, that is an additive table of verification attempts, not a
password column on this one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from backend.models.vehicle import Vehicle


class Customer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A person who brings a vehicle to the workshop.

    Relationships: one customer owns many vehicles. Milestone 5 adds
    ``jobs.customer_id``.
    """

    __tablename__ = "customers"
    __table_args__ = (
        # Reception searches by the start of a name far more often than by a
        # substring, so a plain btree earns its keep. If substring search
        # becomes the common case, this wants a trigram index instead.
        Index("ix_customers_full_name", "full_name"),
    )

    # Stored in E.164 form so one person always resolves to one record,
    # whatever format they type at the kiosk.
    phone: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Archived rather than deleted: a customer's history must survive a
    # receptionist tidying up the list, and Milestone 5 will hang jobs off
    # this row.
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # lazy="raise": an unintended lazy load in async SQLAlchemy surfaces as
    # MissingGreenlet at runtime, often during response serialisation. Raising
    # at development time instead forces callers to eager-load explicitly.
    vehicles: Mapped[list[Vehicle]] = relationship(
        back_populates="customer",
        lazy="raise",
        order_by="Vehicle.registration",
    )

    def __repr__(self) -> str:
        """Return a debug representation."""
        return f"<Customer {self.full_name} {self.phone}>"
