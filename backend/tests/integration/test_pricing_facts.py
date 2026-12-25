"""What a price suggestion is based on (app/integrations/pricing.py)."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.clock import utc_now
from app.integrations.pricing import tour_facts
from app.modules.bookings.models import BookingStatus
from app.modules.catalog.models import Category, Destination
from app.modules.pricing.models import PriceLowest
from app.modules.tours.models import PriceChange, Tour, TourDate, TourStatus
from app.modules.users.models import ApprovalStatus, User
from app.pricing_config import TourFacts
from tests.factories import (
    make_booking,
    make_catalog,
    make_provider,
    make_tour,
    make_tour_date,
    make_user,
)

LIVE = TourStatus.published


class World:
    """One tour, and others in the same place and category."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    category: Category
    destination: Destination
    provider: User
    tour: Tour

    async def tour_of(self, provider: User | None = None, price: str = "100", **more: Any) -> Tour:
        values: dict[str, Any] = {
            "status": LIVE,
            "category": self.category,
            "destination": self.destination,
            "price_per_person": Decimal(price),
            "with_image": False,
        }
        provider = provider or await make_provider(self.session)
        return await make_tour(self.session, provider, **values | more)

    async def similar(self) -> tuple[Decimal | None, int]:
        date = await make_tour_date(self.session, self.tour, days_from_now=20)
        facts = (await tour_facts(self.session, self.tour, [date], utc_now()))[date.id]
        await self.session.delete(date)
        await self.session.flush()
        return facts.similar_price, facts.similar_providers


@pytest.fixture
async def world(db_session: AsyncSession) -> World:
    world = World(db_session)
    world.category, world.destination = await make_catalog(db_session)
    world.provider = await make_provider(db_session)
    world.tour = await world.tour_of(world.provider)
    return world


async def _one(session: AsyncSession, tour: Tour, date: TourDate) -> TourFacts:
    return (await tour_facts(session, tour, [date], utc_now()))[date.id]


async def test_only_accepted_and_completed_bookings_are_sold(
    db_session: AsyncSession, world: World
) -> None:
    date = await make_tour_date(db_session, world.tour, capacity=40, days_from_now=20)
    other = await make_tour_date(db_session, world.tour, capacity=40, days_from_now=21)
    for travelers, status in enumerate(BookingStatus, start=1):
        await make_booking(
            db_session,
            await make_user(db_session),
            world.tour,
            date,
            status=status,
            travelers=travelers,
        )
    await make_booking(
        db_session,
        await make_user(db_session),
        world.tour,
        other,
        status=BookingStatus.accepted,
        travelers=9,
    )
    sold = [
        travelers
        for travelers, status in enumerate(BookingStatus, start=1)
        if status in (BookingStatus.accepted, BookingStatus.completed)
    ]
    facts = await _one(db_session, world.tour, date)
    assert (facts.sold, facts.bookings, len(sold)) == (sum(sold), 2, 2)
    assert (facts.capacity, facts.places_left) == (40, date.available_capacity)


async def test_a_date_nobody_booked(db_session: AsyncSession, world: World) -> None:
    date = await make_tour_date(db_session, world.tour, price_per_person=Decimal(80))
    facts = await _one(db_session, world.tour, date)
    assert (facts.sold, facts.bookings, facts.price, facts.reference_price) == (0, 0, 80, 80)
    assert (facts.changed_at, facts.lowest_price, facts.similar_price) == (None, None, None)


async def test_the_price_of_30_days_ago_and_the_last_change(
    db_session: AsyncSession, world: World
) -> None:
    now, tour = utc_now(), world.tour
    follows = await make_tour_date(db_session, tour, created_at=now - timedelta(days=60))
    own = await make_tour_date(
        db_session,
        tour,
        days_from_now=9,
        created_at=now - timedelta(days=60),
        price_per_person=Decimal(130),
    )
    for date, old, new, days in ((None, 70, 90, 40), (None, 90, 100, 9), (own, 120, 130, 5)):
        db_session.add(
            PriceChange(
                tour_id=tour.id,
                tour_date_id=date.id if date else None,
                old_price=Decimal(old),
                new_price=Decimal(new),
                created_at=now - timedelta(days=days),
            )
        )
    db_session.add(PriceLowest(tour_id=tour.id, lowest_price=Decimal(60)))
    await db_session.flush()
    facts = await tour_facts(db_session, tour, [follows, own], now)
    assert [(f.price, f.reference_price, f.changed_at) for f in facts.values()] == [
        (100, 90, now - timedelta(days=9)),
        (130, 120, now - timedelta(days=5)),
    ]
    assert {f.lowest_price for f in facts.values()} == {60}


async def test_five_providers_give_the_middle_and_four_nothing(world: World) -> None:
    for price in ("50", "90", "110", "400"):
        await world.tour_of(price=price)
    assert await world.similar() == (None, 4)
    await world.tour_of(price="120")
    assert await world.similar() == (Decimal("110.00"), 5)
    await world.tour_of(price="121")  # an even number: between the two in the middle
    assert await world.similar() == (Decimal("115.00"), 6)


async def test_what_does_not_count_as_similar(db_session: AsyncSession, world: World) -> None:
    for _ in range(4):
        await world.tour_of()
    await world.tour_of(world.provider, "10")  # their own
    for status in set(TourStatus) - {LIVE}:
        await world.tour_of(price="10", status=status)
    for approval in set(ApprovalStatus) - {ApprovalStatus.approved}:
        hidden = await make_provider(db_session, approval_status=approval)
        await world.tour_of(hidden, "10")
    category, destination = await make_catalog(db_session)
    await world.tour_of(price="10", category=category)
    await world.tour_of(price="10", destination=destination)
    await world.tour_of(price="10", duration_days=2)
    assert await world.similar() == (None, 4)


async def test_a_provider_with_many_tours_counts_once(
    db_session: AsyncSession, world: World
) -> None:
    for price in ("90", "100", "110", "120"):
        await world.tour_of(price=price)
    big = await make_provider(db_session)
    for _ in range(20):
        await world.tour_of(big, "500")
    assert await world.similar() == (Decimal("110.00"), 5)


async def test_tours_of_one_length_are_compared_by_day(
    db_session: AsyncSession, world: World
) -> None:
    world.tour = await world.tour_of(world.provider, "100", duration_days=2)
    for _ in range(5):
        await world.tour_of(price="300", duration_days=3)
    await world.tour_of(price="10", duration_days=4)
    await world.tour_of(price="10", duration_days=1)
    assert await world.similar() == (Decimal("200.00"), 5)


@pytest.mark.parametrize(
    ("days", "other", "same"), [(7, 4, True), (7, 8, False), (8, 7, False), (8, 30, True)]
)
async def test_the_edges_of_the_lengths(world: World, days: int, other: int, same: bool) -> None:
    world.tour = await world.tour_of(world.provider, duration_days=days)
    await world.tour_of(duration_days=other)
    assert (await world.similar())[1] == int(same)


async def test_similar_tours_count_with_their_from_price(world: World) -> None:
    for _ in range(5):
        await world.tour_of(price="100", from_price=Decimal(70))
    assert await world.similar() == (Decimal("70.00"), 5)


async def test_a_hundred_dates_need_as_many_queries_as_one(
    engine: AsyncEngine, db_session: AsyncSession, world: World
) -> None:
    dates = [await make_tour_date(db_session, world.tour, days_from_now=5 + i) for i in range(100)]
    asked: list[str] = []

    def count(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        asked.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", count)
    try:
        found = []
        for some in (dates[:1], dates):
            asked.clear()
            assert len(await tour_facts(db_session, world.tour, some, utc_now())) == len(some)
            found.append(len(asked))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count)
    assert found[0] == found[1] <= 4
    assert await tour_facts(db_session, world.tour, [], utc_now()) == {}
