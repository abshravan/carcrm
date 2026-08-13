"""Data access for staff users."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.user import User, UserRole
from backend.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    """Queries over the ``users`` table."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, User)

    async def get_by_email(self, email: str) -> User | None:
        """Return the user with ``email``, or ``None``.

        The lookup is case-insensitive: staff type their address at a kiosk
        keyboard, and ``Jo@shop.com`` must find ``jo@shop.com``.
        """
        stmt = select(User).where(func.lower(User.email) == email.strip().lower())
        return (await self._session.scalars(stmt)).first()

    async def email_exists(self, email: str) -> bool:
        """Return ``True`` when an account already uses ``email``."""
        stmt = (
            select(func.count())
            .select_from(User)
            .where(func.lower(User.email) == email.strip().lower())
        )
        return bool(await self._session.scalar(stmt))

    async def list_by_role(
        self, role: UserRole, *, limit: int = 50, offset: int = 0
    ) -> tuple[list[User], int]:
        """Return one page of users holding ``role``, plus the total count."""
        base = select(User).where(User.role == role)
        page = list((await self._session.scalars(base.limit(limit).offset(offset))).all())
        total = (
            await self._session.scalar(
                select(func.count()).select_from(User).where(User.role == role)
            )
        ) or 0
        return page, total
