"""What a date costs, the "from" price of a tour, and what they were at an earlier time."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.modules.tours.models import PriceChange, Tour, TourDate, TourDateStatus, TourStatus
from app.modules.tours.pricing import (
    last_change,
    listed_price,
    price_at,
    price_log,
    price_of,
    refresh_from_price,
    refresh_from_prices,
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
    tour.from_price = None  # as the version before saves a new tour
    assert listed_price(tour) == 50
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
        return price_at(await price_log(db_session, tour), tour, date, now - timedelta(days=days))

    assert [await ago(30), await ago(7), await ago(0)] == [50, 60, 80]
    assert last_change(await price_log(db_session, tour), date) == now - timedelta(days=5)


async def test_a_newer_date_starts_with_its_first_price(
    db_session: AsyncSession, tour: Tour
) -> None:
    now = utc_now()
    date = await make_tour_date(
        db_session, tour, created_at=now - timedelta(days=3), price_per_person=Decimal(70)
    )
    await _changed(db_session, tour, date, "70", "90", now - timedelta(days=1))
    assert price_at(await price_log(db_session, tour), tour, date, now - timedelta(days=30)) == 70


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
    assert price_at(await price_log(db_session, tour), tour, date, now - timedelta(days=11)) == 50
    assert price_at(await price_log(db_session, tour), tour, date, now - timedelta(days=7)) == 60


async def test_a_tour_change_counts_only_for_dates_that_follow_it(
    db_session: AsyncSession, tour: Tour
) -> None:
    now = utc_now()
    follows = await make_tour_date(db_session, tour, days_from_now=5)
    own = await make_tour_date(db_session, tour, days_from_now=6, price_per_person=Decimal(80))
    assert last_change(await price_log(db_session, tour), follows) is None
    await _changed(db_session, tour, None, "50", "60", now)
    assert last_change(await price_log(db_session, tour), follows) == now
    assert last_change(await price_log(db_session, tour), own) is None
    # Another date's change is not this one's.
    await _changed(db_session, tour, own, "80", "90", now + timedelta(hours=1))
    assert last_change(await price_log(db_session, tour), follows) == now


# --- the scheduled correction --------------------------------------------------------

Sessions = async_sessionmaker[AsyncSession]


async def _two_live_tours(sessions: Sessions) -> tuple[Tour, Tour]:
    """Both with a cheap date and one at 60, and with the right "from" price of 40."""
    async with sessions() as s:
        provider = await make_provider(s)
        tours = [await make_tour(s, provider, status=TourStatus.published) for _ in range(2)]
        for tour in tours:
            await make_tour_date(s, tour, days_from_now=5, price_per_person=Decimal(40))
            await make_tour_date(s, tour, days_from_now=9, price_per_person=Decimal(60))
            await refresh_from_price(s, tour, utc_now())
        await s.commit()
    return tours[0], tours[1]


async def _saved(sessions: Sessions, tour: Tour) -> tuple[Decimal | None, datetime]:
    async with sessions() as s:
        fresh = await s.get_one(Tour, tour.id)
        return fresh.from_price, fresh.updated_at


async def test_a_cheapest_date_that_sold_out_or_started_is_corrected(sessions: Sessions) -> None:
    sold_out, started = await _two_live_tours(sessions)
    now = utc_now()
    assert await refresh_from_prices(sessions, now) == 0
    before = [await _saved(sessions, t) for t in (sold_out, started)]
    async with sessions() as s:
        await s.execute(
            update(TourDate)
            .where(TourDate.tour_id == sold_out.id, TourDate.price_per_person == 40)
            .values(reserved_capacity=TourDate.capacity)
        )
        await s.commit()
    assert await refresh_from_prices(sessions, now) == 1
    assert await refresh_from_prices(sessions, now) == 0
    later = now + timedelta(days=6)  # the cheap date of the other one has started
    assert await refresh_from_prices(sessions, later) == 1
    after = [await _saved(sessions, t) for t in (sold_out, started)]
    assert [price for price, _ in after] == [60, 60]
    assert [at for _, at in after] == [at for _, at in before]  # nobody edited the tour


async def test_the_correction_leaves_a_tour_that_is_in_use_for_later(sessions: Sessions) -> None:
    held, free = await _two_live_tours(sessions)
    later = utc_now() + timedelta(days=6)
    async with sessions() as booking:
        await booking.get_one(Tour, held.id, with_for_update={"read": True})
        assert await refresh_from_prices(sessions, later) == 1
        assert (await _saved(sessions, free))[0] == 60
        assert (await _saved(sessions, held))[0] == 40
    assert await refresh_from_prices(sessions, later) == 1
    assert (await _saved(sessions, held))[0] == 60


async def test_the_correction_works_in_batches_on_live_tours(sessions: Sessions) -> None:
    first, _ = await _two_live_tours(sessions)
    async with sessions() as s:
        offline = await make_tour(s, await make_provider(s), from_price=Decimal(1))
        # As the version before saves a new tour: no "from" price yet.
        await s.execute(update(Tour).where(Tour.id == first.id).values(from_price=None))
        await s.commit()
    later = utc_now() + timedelta(days=6)
    assert await refresh_from_prices(sessions, later, batch=1) == 1
    assert await refresh_from_prices(sessions, later, batch=1) == 1
    assert await refresh_from_prices(sessions, later, batch=1) == 0
    async with sessions() as s:
        prices = (await s.scalars(select(Tour.from_price).order_by(Tour.from_price))).all()
        assert prices == [1, 60, 60]
        assert (await s.get_one(Tour, offline.id)).from_price == 1
