import datetime as dt
import uuid

from sqlalchemy import Select, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import ORMOption

from app.core.db import count_rows
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import ApprovalStatus, ProviderProfile

CARD_RELATIONS: tuple[ORMOption, ...] = (
    selectinload(Tour.category),
    selectinload(Tour.destination),
    selectinload(Tour.provider),
    selectinload(Tour.images),
    selectinload(Tour.policy),
)
WITH_RELATIONS: tuple[ORMOption, ...] = (*CARD_RELATIONS, selectinload(Tour.features))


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

    async def count_of_provider(self, provider_id: uuid.UUID) -> int:
        """Holds a lock until the commit, so that two new tours are counted one after another."""
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"tours-of:{provider_id}"},
        )
        stmt = select(func.count()).select_from(Tour).where(Tour.provider_id == provider_id)
        return (await self.session.execute(stmt)).scalar_one()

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
        stmt = select(TourDate).where(TourDate.tour_id == tour_id).order_by(TourDate.starts_at)
        return list((await self.session.execute(stmt)).scalars())

    async def date_exists(self, tour_id: uuid.UUID, date: dt.date) -> bool:
        stmt = select(TourDate.id).where(TourDate.tour_id == tour_id, TourDate.date == date)
        return (await self.session.execute(stmt)).first() is not None

    async def lock_own_date(
        self, date_id: uuid.UUID, provider_id: uuid.UUID | None
    ) -> tuple[TourDate, Tour] | None:
        """Lock one date (of this provider's tours, or any with None), and its tour
        first, in the platform's lock order. Every change of a date must hold both: its price,
        places, status and start can all move the tour's "from" price."""
        stmt = (
            select(Tour).join(TourDate, TourDate.tour_id == Tour.id).where(TourDate.id == date_id)
        )
        if provider_id is not None:
            stmt = stmt.where(Tour.provider_id == provider_id)
        tour = (
            await self.session.execute(
                # Only the tour here: the date is locked after it.
                stmt.with_for_update(of=Tour).execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if tour is None:
            return None
        date_stmt = (
            select(TourDate)
            .where(TourDate.id == date_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(date_stmt)).scalar_one(), tour

    async def lock_dates_not_started(self, tour_id: uuid.UUID, now: dt.datetime) -> list[TourDate]:
        stmt = (
            select(TourDate)
            .where(TourDate.tour_id == tour_id, TourDate.starts_at > now)
            .order_by(TourDate.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return list((await self.session.execute(stmt)).scalars())

    async def dates_with_open_bookings(self, date_ids: list[uuid.UUID]) -> list[uuid.UUID]:
        """Those of the dates that have bookings which can still take place."""
        from app.modules.bookings.models import Booking
        from app.modules.bookings.states import OPEN_STATUSES

        if not date_ids:
            return []
        stmt = (
            select(Booking.tour_date_id)
            .where(
                Booking.tour_date_id.in_(date_ids),
                Booking.status.in_(OPEN_STATUSES),
            )
            .distinct()
        )
        return list((await self.session.execute(stmt)).scalars())
