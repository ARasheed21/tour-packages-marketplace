import uuid

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.db import count_rows
from app.modules.users.models import ApprovalStatus, ProviderProfile


def _filtered(status: ApprovalStatus | None) -> Select[ProviderProfile]:
    stmt = select(ProviderProfile)
    return stmt if status is None else stmt.where(ProviderProfile.approval_status == status)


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
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update(of=ProviderProfile)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_page(
        self, status: ApprovalStatus | None, limit: int, before_id: uuid.UUID | None
    ) -> list[ProviderProfile]:
        """Newest first, keyset on id (UUIDv7 ids are time-ordered). Fetches limit + 1."""
        stmt = (
            _filtered(status)
            .options(selectinload(ProviderProfile.user))
            .order_by(ProviderProfile.id.desc())
            .limit(limit + 1)
        )
        if before_id is not None:
            stmt = stmt.where(ProviderProfile.id < before_id)
        return list((await self.session.execute(stmt)).scalars())

    async def count(self, status: ApprovalStatus | None) -> int:
        return await count_rows(self.session, _filtered(status))
