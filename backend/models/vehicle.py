"""Vehicle model.

A vehicle belongs to exactly one customer at a time. Ownership can move — cars
are sold — so ``customer_id`` is mutable, and the vehicle keeps its identity
and history across the change rather than being re-registered.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from backend.models.customer import Customer


class Vehicle(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A car booked into the workshop."""

    __tablename__ = "vehicles"
    __table_args__ = (
        # Every "what is this customer driving?" screen filters on the owner,
        # and PostgreSQL does not index a foreign key for you.
        Index("ix_vehicles_customer_id", "customer_id"),
        Index("ix_vehicles_make_model", "make", "model"),
        # Defence in depth behind the schema validation: a typo'd year is a
        # silent data-quality problem that only shows up in Milestone 13's
        # reports, long after anyone remembers the booking.
        CheckConstraint(
            "year IS NULL OR (year >= 1885 AND year <= 2100)",
            name="year_plausible",
        ),
    )

    # Canonical: uppercase, alphanumeric only. Unique, because a plate is how
    # the workshop identifies a car — two rows for "AB12 CDE" and "ab12cde"
    # would split one vehicle's service history in half.
    registration: Mapped[str] = mapped_column(String(15), unique=True, index=True, nullable=False)

    # The vehicle's true identity, but optional: it is stamped on the car, not
    # on the key fob, and reception often books a job without walking outside.
    # Unique where present — PostgreSQL allows many NULLs in a unique index.
    vin: Mapped[str | None] = mapped_column(String(17), unique=True, nullable=True)

    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        # RESTRICT, not CASCADE: customers are archived rather than deleted, so
        # a delete that would orphan vehicles is a bug worth surfacing loudly.
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
    )

    make: Mapped[str] = mapped_column(String(60), nullable=False)
    model: Mapped[str] = mapped_column(String(60), nullable=False)
    colour: Mapped[str | None] = mapped_column(String(40), nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    customer: Mapped[Customer] = relationship(back_populates="vehicles", lazy="raise")

    def __repr__(self) -> str:
        """Return a debug representation."""
        return f"<Vehicle {self.registration} {self.make} {self.model}>"
