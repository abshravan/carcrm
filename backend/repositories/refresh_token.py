"""Data access for refresh tokens."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, cast

from sqlalchemy import CursorResult, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.refresh_token import RefreshToken
from backend.repositories.base import BaseRepository


class RefreshTokenRepository(BaseRepository[RefreshToken]):
    """Queries over the ``refresh_tokens`` table."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, RefreshToken)

    async def get_by_jti(self, jti: str) -> RefreshToken | None:
        """Return the record for ``jti``, or ``None`` when it was never issued."""
        stmt = select(RefreshToken).where(RefreshToken.jti == jti)
        return (await self._session.scalars(stmt)).first()

    async def revoke(self, token: RefreshToken, *, now: datetime) -> None:
        """Mark a single token as revoked."""
        token.revoked_at = now
        await self._session.flush()

    async def revoke_all_for_user(self, user_id: uuid.UUID, *, now: datetime) -> int:
        """Revoke every live token for a user, returning how many were affected.

        Used when an account is deactivated: an owner disabling a departing
        technician expects their sessions to end, not to survive until expiry.
        """
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        result = await self._session.execute(stmt)
        await self._session.flush()
        # CursorResult carries rowcount; the base Result protocol does not.
        return int(cast("CursorResult[Any]", result).rowcount or 0)

    async def delete_expired(self, *, now: datetime) -> int:
        """Delete tokens that expired before ``now``, returning the count.

        Housekeeping: revoked and expired rows have no further use, and the
        table would otherwise grow without bound.
        """
        stmt = select(RefreshToken).where(RefreshToken.expires_at < now)
        expired = list((await self._session.scalars(stmt)).all())
        for token in expired:
            await self._session.delete(token)
        await self._session.flush()
        return len(expired)
