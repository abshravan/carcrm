"""Data access for kiosk devices."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.kiosk_device import KioskDevice
from backend.repositories.base import BaseRepository


class KioskDeviceRepository(BaseRepository[KioskDevice]):
    """Queries over the ``kiosk_devices`` table."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, KioskDevice)

    async def get_by_token_hash(self, token_hash: str) -> KioskDevice | None:
        """Return the device with this token digest, or ``None``.

        Takes an already-hashed value: hashing here would put a security
        decision in the data layer, where it is easy to miss.
        """
        stmt = select(KioskDevice).where(KioskDevice.token_hash == token_hash)
        return (await self._session.scalars(stmt)).first()

    async def list_all(self, *, limit: int = 50, offset: int = 0) -> tuple[list[KioskDevice], int]:
        """Return one page of devices, newest first, plus the total."""
        stmt = (
            select(KioskDevice).order_by(KioskDevice.created_at.desc()).limit(limit).offset(offset)
        )
        records = list((await self._session.scalars(stmt)).all())
        total = (await self._session.scalar(select(func.count()).select_from(KioskDevice))) or 0
        return records, total
