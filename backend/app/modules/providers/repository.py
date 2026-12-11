import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.users.models import ApprovalStatus, ProviderProfile


class ProviderRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(
        self, profile_id: uuid.UUID, *, for_update: bool = False
    ) -> ProviderProfile | None:
        stmt = (
            select(ProviderProfile)
            .where(ProviderProfile.id == profile_id)
            .options(selectinload(ProviderProfile.user))
        )
        if for_update:
            stmt = stmt.with_for_update(of=ProviderProfile)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_page(
        self, status: ApprovalStatus | None, limit: int, before_id: uuid.UUID | None
    ) -> list[ProviderProfile]:
        """Newest first, keyset on id (UUIDv7 ids are time-ordered). Fetches limit + 1."""
        stmt = (
            select(ProviderProfile)
            .options(selectinload(ProviderProfile.user))
            .order_by(ProviderProfile.id.desc())
            .limit(limit + 1)
        )
        if status is not None:
            stmt = stmt.where(ProviderProfile.approval_status == status)
        if before_id is not None:
            stmt = stmt.where(ProviderProfile.id < before_id)
        return list((await self.session.execute(stmt)).scalars())
