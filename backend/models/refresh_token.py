"""Refresh token records.

JWTs are self-contained and cannot be withdrawn once issued, so logout and
"revoke this technician's access" need server-side state. Only refresh tokens
are tracked: access tokens are short-lived and checking every one against the
database would undo the point of using JWTs at all.

Only the ``jti`` is stored, never the token itself — a leaked table gives an
attacker no usable credential.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class RefreshToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A refresh token that has been issued and not yet expired or revoked."""

    __tablename__ = "refresh_tokens"
    __table_args__ = (
        # Revocation-on-logout looks a token up by jti; the login flow and the
        # "revoke everything for this user" path scan by user_id.
        Index("ix_refresh_tokens_user_id_revoked_at", "user_id", "revoked_at"),
    )

    jti: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def is_usable(self, *, now: datetime) -> bool:
        """Return ``True`` when this token may still be exchanged.

        ``expires_at`` is normalised to UTC before comparison. PostgreSQL
        returns an aware datetime, but SQLite has no timezone support and hands
        back a naive one — comparing the two raises ``TypeError``, which would
        turn a routine token check into a 500.
        """
        expires_at = self.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        return self.revoked_at is None and expires_at > now
