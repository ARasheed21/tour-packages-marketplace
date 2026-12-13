import uuid
from dataclasses import dataclass

from sqlalchemy import Select, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.db import contains_pattern, count_rows
from app.modules.users.models import ApprovalStatus, ProviderProfile, User


@dataclass(frozen=True)
class ProviderFilters:
    status: ApprovalStatus | None = None
    q: str | None = None


def _filtered(filters: ProviderFilters) -> Select[ProviderProfile]:
    stmt = select(ProviderProfile)
    if filters.status is not None:
        stmt = stmt.where(ProviderProfile.approval_status == filters.status)
    if filters.q:
        pattern = contains_pattern(filters.q)
        columns = (ProviderProfile.business_name, User.name, User.email)
        stmt = stmt.join(ProviderProfile.user).where(
            or_(*(column.ilike(pattern, escape="\\") for column in columns))
        )
    return stmt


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
        self, filters: ProviderFilters, limit: int, before_id: uuid.UUID | None
    ) -> list[ProviderProfile]:
        """Newest first, keyset on id (UUIDv7 ids are time-ordered). Fetches limit + 1."""
        stmt = (
            _filtered(filters)
            .options(selectinload(ProviderProfile.user))
            .order_by(ProviderProfile.id.desc())
            .limit(limit + 1)
        )
        if before_id is not None:
            stmt = stmt.where(ProviderProfile.id < before_id)
        return list((await self.session.execute(stmt)).scalars())

    async def count(self, filters: ProviderFilters) -> int:
        return await count_rows(self.session, _filtered(filters))
