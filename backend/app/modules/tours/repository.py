import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import ORMOption

from app.modules.tours.models import Tour, TourStatus

_WITH_RELATIONS: tuple[ORMOption, ...] = (
    selectinload(Tour.category),
    selectinload(Tour.destination),
    selectinload(Tour.provider),
    selectinload(Tour.images),
)


class TourRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(
        self,
        tour_id: uuid.UUID,
        *,
        provider_id: uuid.UUID | None = None,
        for_update: bool = False,
    ) -> Tour | None:
        """Load a tour with its relations, always from the database.

        With provider_id, another provider's tour is reported as missing."""
        stmt = (
            select(Tour)
            .where(Tour.id == tour_id)
            .options(*_WITH_RELATIONS)
            .execution_options(populate_existing=True)
        )
        if provider_id is not None:
            stmt = stmt.where(Tour.provider_id == provider_id)
        if for_update:
            stmt = stmt.with_for_update(of=Tour)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_page(
        self,
        *,
        provider_id: uuid.UUID | None,
        status: TourStatus | None,
        limit: int,
        before_id: uuid.UUID | None,
    ) -> list[Tour]:
        """Newest first, keyset on id. Fetches limit + 1."""
        stmt = select(Tour).options(*_WITH_RELATIONS).order_by(Tour.id.desc()).limit(limit + 1)
        if provider_id is not None:
            stmt = stmt.where(Tour.provider_id == provider_id)
        if status is not None:
            stmt = stmt.where(Tour.status == status)
        if before_id is not None:
            stmt = stmt.where(Tour.id < before_id)
        return list((await self.session.execute(stmt)).scalars())
