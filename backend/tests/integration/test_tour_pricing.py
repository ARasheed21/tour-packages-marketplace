"""What a date costs, the "from" price of a tour, and what they were at an earlier time."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.modules.tours.models import PriceChange, Tour, TourDate, TourDateStatus, TourStatus
from app.modules.tours.pricing import (
    last_change,
    listed_price,
    price_at,
    price_of,
    refresh_from_price,
)
from app.modules.users.models import User
from tests.factories import make_provider, make_tour, make_tour_date


def money(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


@pytest.fixture
async def tour(db_session: AsyncSession, provider: User) -> Tour:
    return await make_tour(db_session, provider, status=TourStatus.published)


async def _changed(
    session: AsyncSession,
    tour: Tour,
    date: TourDate | None,
    old: str | None,
    new: str | None,
    at: datetime,
) -> None:
    """A change in the log, and the price it left."""
    session.add(
        PriceChange(
            tour_id=tour.id,
            tour_date_id=date.id if date else None,
            old_price=money(old),
            new_price=money(new),
            created_at=at,
        )
    )
    (date or tour).price_per_person = money(new)
    await session.flush()


async def test_a_date_without_a_price_costs_what_the_tour_costs(
    db_session: AsyncSession, tour: Tour
) -> None:
    assert price_of(tour, await make_tour_date(db_session, tour)) == Decimal("50.00")


async def test_a_dates_own_price_wins(db_session: AsyncSession, tour: Tour) -> None:
    date = await make_tour_date(db_session, tour, price_per_person=Decimal(80))
    assert price_of(tour, date) == 80


async def test_from_price_is_the_lowest_that_can_be_booked(
    db_session: AsyncSession, tour: Tour
) -> None:
    closed = TourDateStatus.closed
    await make_tour_date(
        db_session, tour, days_from_now=3, status=closed, price_per_person=Decimal(40)
    )
    await make_tour_date(db_session, tour, days_from_now=-1, price_per_person=Decimal(41))
    await make_tour_date(
        db_session, tour, days_from_now=4, capacity=2, reserved=2, price_per_person=Decimal(42)
    )
    await make_tour_date(db_session, tour, days_from_now=5, price_per_person=Decimal(60))
    await refresh_from_price(db_session, tour, utc_now())
    assert (tour.from_price, listed_price(tour)) == (60, 60)
    # A date that follows the tour counts with the tour's price.
    await make_tour_date(db_session, tour, days_from_now=6)
    await refresh_from_price(db_session, tour, utc_now())
    assert tour.from_price == 50


async def test_from_price_without_an_open_date_is_the_tours_price(
    db_session: AsyncSession, tour: Tour
) -> None:
    assert (tour.from_price, listed_price(tour)) == (None, 50)  # as the version before saves it
    await refresh_from_price(db_session, tour, utc_now())
    assert tour.from_price == 50


async def test_a_draft_without_a_price_has_no_from_price(
    db_session: AsyncSession, provider: User
) -> None:
    draft = await make_tour(db_session, provider, price_per_person=None)
    await make_tour_date(db_session, draft)
    await refresh_from_price(db_session, draft, utc_now())
    assert (draft.from_price, listed_price(draft)) == (None, None)


async def test_the_price_at_an_earlier_time_comes_from_the_log(
    db_session: AsyncSession, tour: Tour
) -> None:
    now = utc_now()
    date = await make_tour_date(db_session, tour, created_at=now - timedelta(days=60))
    await _changed(db_session, tour, None, "50", "60", now - timedelta(days=10))
    await _changed(db_session, tour, date, None, "80", now - timedelta(days=5))

    async def ago(days: int) -> Decimal:
        return await price_at(db_session, tour, date, now - timedelta(days=days))

    assert [await ago(30), await ago(7), await ago(0)] == [50, 60, 80]
    assert await last_change(db_session, tour, date) == now - timedelta(days=5)


async def test_a_newer_date_starts_with_its_first_price(
    db_session: AsyncSession, tour: Tour
) -> None:
    now = utc_now()
    date = await make_tour_date(
        db_session, tour, created_at=now - timedelta(days=3), price_per_person=Decimal(70)
    )
    await _changed(db_session, tour, date, "70", "90", now - timedelta(days=1))
    assert await price_at(db_session, tour, date, now - timedelta(days=30)) == 70


async def test_a_time_when_the_tour_had_no_price_uses_the_next_one(
    db_session: AsyncSession, tour: Tour
) -> None:
    """A provider can empty the price while the tour is offline. Nobody could book then."""
    now = utc_now()
    tour.status = TourStatus.unpublished
    date = await make_tour_date(db_session, tour, created_at=now - timedelta(days=60))
    await _changed(db_session, tour, None, "50", None, now - timedelta(days=10))
    await _changed(db_session, tour, None, None, "60", now - timedelta(days=5))
    await _changed(db_session, tour, None, "60", "70", now - timedelta(days=1))
    assert await price_at(db_session, tour, date, now - timedelta(days=11)) == 50
    assert await price_at(db_session, tour, date, now - timedelta(days=7)) == 60


async def test_a_tour_change_counts_only_for_dates_that_follow_it(
    db_session: AsyncSession, tour: Tour
) -> None:
    now = utc_now()
    follows = await make_tour_date(db_session, tour, days_from_now=5)
    own = await make_tour_date(db_session, tour, days_from_now=6, price_per_person=Decimal(80))
    assert await last_change(db_session, tour, follows) is None
    await _changed(db_session, tour, None, "50", "60", now)
    assert await last_change(db_session, tour, follows) == now
    assert await last_change(db_session, tour, own) is None
    # Another date's change is not this one's.
    await _changed(db_session, tour, own, "80", "90", now + timedelta(hours=1))
    assert await last_change(db_session, tour, follows) == now
