"""Migration 0031: which reviews are confirmed, and the ratings that follow."""

from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.modules.bookings.models import BookingStatus
from app.modules.tours.models import Tour, TourStatus
from tests.factories import (
    make_booking,
    make_provider,
    make_review,
    make_tour,
    make_tour_date,
    make_user,
)
from tests.integration.test_audit_migration import _migrate

Sessions = async_sessionmaker[AsyncSession]


async def test_ratings_count_confirmed_travelers_and_come_back(
    engine: AsyncEngine, sessions: Sessions
) -> None:
    async with sessions() as s:
        provider = await make_provider(s)
        mixed = await make_tour(s, provider, status=TourStatus.published)
        only_unknown = await make_tour(s, provider, status=TourStatus.published)
        for tour, google, rating in (
            (mixed, True, 3),
            (mixed, False, 5),
            (only_unknown, False, 5),
        ):
            traveler = await make_user(s, google=google)
            date = await make_tour_date(s, tour, days_from_now=-2 - rating)
            booking = await make_booking(s, traveler, tour, date, status=BookingStatus.completed)
            await make_review(s, booking, rating=rating)
        await s.commit()

    async def ratings() -> list[tuple[int, Decimal]]:
        async with sessions() as s:
            # Only these columns: before this migration the others of today don't all exist.
            columns = select(Tour.review_count, Tour.average_rating)
            found = [
                (await s.execute(columns.where(Tour.id == t.id))).one()
                for t in (mixed, only_unknown)
            ]
            return [(count, average) for count, average in found]

    try:
        await _migrate(engine, "downgrade", "0030")
        assert await ratings() == [(2, Decimal("4.00")), (1, Decimal("5.00"))]
        await _migrate(engine, "upgrade", "head")
        assert await ratings() == [(1, Decimal("3.00")), (0, Decimal("0.00"))]
        async with engine.connect() as conn:
            rows = await conn.execute(text("SELECT confirmed FROM reviews ORDER BY rating"))
            assert list(rows.scalars()) == [True, False, False]
    finally:
        await _migrate(engine, "upgrade", "head")
