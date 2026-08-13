"""Kiosk device model.

A kiosk is a tablet in the workshop's reception area. It authenticates as a
*device*, not as a person: customers do not have accounts, and asking them to
create one at a self-service terminal would defeat the point of the terminal.

The trust boundary is therefore physical — you must be standing in the workshop
to use an enrolled device. That is a deliberate, documented trade-off; see
``docs/architecture.md``.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class KioskDevice(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A terminal authorised to run the customer kiosk."""

    __tablename__ = "kiosk_devices"

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    location: Mapped[str | None] = mapped_column(String(120), nullable=True)

    # Only the SHA-256 digest is stored — the plaintext token exists once, at
    # enrolment, and is never recoverable afterwards.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Lets an owner spot a terminal that has stopped checking in, which usually
    # means it has been unplugged or carried off.
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        """Return a debug representation that never includes the token hash."""
        return f"<KioskDevice {self.name} active={self.is_active}>"
