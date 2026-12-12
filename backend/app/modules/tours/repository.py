import datetime as dt
import uuid

from sqlalchemy import Select, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import ORMOption

from app.core.db import count_rows
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import ApprovalStatus, ProviderProfile

WITH_RELATIONS: tuple[ORMOption, ...] = (
    selectinload(Tour.category),
    selectinload(Tour.destination),
    selectinload(Tour.provider),
    selectinload(Tour.images),
)


def _filtered(provider_id: uuid.UUID | None, status: TourStatus | None) -> Select[Tour]:
    stmt = select(Tour)
    if provider_id is not None:
        stmt = stmt.where(Tour.provider_id == provider_id)
    if status is not None:
        stmt = stmt.where(Tour.status == status)
    return stmt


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
            .options(*WITH_RELATIONS)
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
        stmt = _filtered(provider_id, status).options(*WITH_RELATIONS)
        stmt = stmt.order_by(Tour.id.desc()).limit(limit + 1)
        if before_id is not None:
            stmt = stmt.where(Tour.id < before_id)
        return list((await self.session.execute(stmt)).scalars())

    async def count(self, provider_id: uuid.UUID | None, status: TourStatus | None) -> int:
        return await count_rows(self.session, _filtered(provider_id, status))

    async def slug_exists(self, slug: str) -> bool:
        stmt = select(Tour.id).where(Tour.slug == slug)
        return (await self.session.execute(stmt)).first() is not None

    async def lock_provider_status(self, tour_id: uuid.UUID) -> ApprovalStatus | None:
        """Hold the tour's provider in its current approval status until commit."""
        stmt = (
            select(ProviderProfile.approval_status)
            .join(Tour, Tour.provider_id == ProviderProfile.id)
            .where(Tour.id == tour_id)
            .with_for_update(of=ProviderProfile, read=True)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def unpublish_all(self, provider_id: uuid.UUID) -> list[uuid.UUID]:
        """Take every published tour of a provider offline. Returns their ids."""
        stmt = (
            update(Tour)
            .where(Tour.provider_id == provider_id, Tour.status == TourStatus.published)
            .values(status=TourStatus.unpublished, is_featured=False)
            .returning(Tour.id)
        )
        return list((await self.session.execute(stmt)).scalars())

    # --- dates -----------------------------------------------------------------

    async def list_dates(self, tour_id: uuid.UUID) -> list[TourDate]:
        stmt = select(TourDate).where(TourDate.tour_id == tour_id).order_by(TourDate.date)
        return list((await self.session.execute(stmt)).scalars())

    async def date_exists(self, tour_id: uuid.UUID, date: dt.date) -> bool:
        stmt = select(TourDate.id).where(TourDate.tour_id == tour_id, TourDate.date == date)
        return (await self.session.execute(stmt)).first() is not None

    async def lock_own_date(
        self, date_id: uuid.UUID, provider_id: uuid.UUID
    ) -> tuple[TourDate, TourStatus] | None:
        """Lock one date of this provider's tours; capacity changes must hold this lock."""
        stmt = (
            select(TourDate, Tour.status)
            .join(Tour, Tour.id == TourDate.tour_id)
            .where(TourDate.id == date_id, Tour.provider_id == provider_id)
            .with_for_update(of=TourDate)
            .execution_options(populate_existing=True)
        )
        row = (await self.session.execute(stmt)).one_or_none()
        return (row[0], row[1]) if row else None
