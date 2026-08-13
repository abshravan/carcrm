"""Staff user model.

Only staff have credentials. Customers walk up to the kiosk and are identified
by phone number against the ``customers`` table (Milestone 2) — putting them in
this table would mean carrying a nullable password column and a role that can
never log in.
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class UserRole(enum.StrEnum):
    """Staff roles, ordered from least to most privileged.

    ``StrEnum`` so a member serialises directly to JSON and compares equal to a
    plain string in tests and query parameters.
    """

    TECHNICIAN = "technician"
    RECEPTION = "reception"
    ADVISOR = "advisor"
    OWNER = "owner"


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A member of workshop staff who can sign in.

    Relationships: none yet. Milestone 5 adds ``jobs.advisor_id`` and
    Milestone 8 ``job_assignments.technician_id``, both referencing this table.
    """

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        """Return a debug representation that never includes the password hash."""
        return f"<User {self.email} role={self.role.value}>"
