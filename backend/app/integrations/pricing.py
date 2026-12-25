"""Where the facts for a price suggestion come from. The rules are in app/pricing_config.py.

Of other providers only what anyone can see on the site: the "from" prices of their live tours.
Never their bookings or places, and never who they are."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.bookings.models import Booking, BookingStatus
from app.modules.pricing.models import PriceLowest
from app.modules.tours.browse import visible
from app.modules.tours.models import Tour, TourDate
from app.modules.tours.pricing import LISTED_PRICE, last_change, price_at, price_log, price_of
from app.pricing_config import MIN_PROVIDERS, REFERENCE, TourFacts

SOLD = (BookingStatus.accepted, BookingStatus.completed)
LENGTHS = ((1, 1), (2, 3), (4, 7), (8, None))  # days: tours of one length can be compared


async def tour_facts(
    session: AsyncSession, tour: Tour, dates: Sequence[TourDate], now: datetime
) -> dict[UUID, TourFacts]:
    """The facts of these dates of one published tour, in the same order. The same number of
    queries for one date as for a hundred."""
    if not dates:
        return {}
    since = now - REFERENCE
    log = await price_log(session, tour, since)
    sold = await _sold(session, dates)
    similar_price, similar_providers = await _similar(session, tour)
    lowest = await session.scalar(
        select(PriceLowest.lowest_price).where(PriceLowest.tour_id == tour.id)
    )
    facts = {}
    for date in dates:
        travelers, bookings = sold.get(date.id, (0, 0))
        facts[date.id] = TourFacts(
            price=price_of(tour, date),
            currency=tour.currency,
            capacity=date.capacity,
            places_left=date.available_capacity,
            sold=travelers,
            bookings=bookings,
            starts_at=date.starts_at,
            changed_at=last_change(log, date),
            reference_price=price_at(log, tour, date, since),
            lowest_price=lowest,
            similar_price=similar_price,
            similar_providers=similar_providers,
        )
    return facts


async def _sold(session: AsyncSession, dates: Sequence[TourDate]) -> dict[UUID, tuple[int, int]]:
    """Travelers and bookings per date. A request that waits for an answer or for its payment
    isn't sold."""
    stmt = (
        select(Booking.tour_date_id, func.sum(Booking.number_of_travelers), func.count())
        .where(Booking.tour_date_id.in_([d.id for d in dates]), Booking.status.in_(SOLD))
        .group_by(Booking.tour_date_id)
    )
    return {
        date_id: (travelers, count) for date_id, travelers, count in await session.execute(stmt)
    }


async def _similar(session: AsyncSession, tour: Tour) -> tuple[Decimal | None, int]:
    """The middle price of similar tours for this tour's days, and how many other providers it
    comes from. Each of them counts once, with the middle of their own tours. No price when they
    are too few."""
    days = tour.duration_days
    assert days is not None  # a published tour is complete
    shortest, longest = next((low, high) for low, high in LENGTHS if high is None or days <= high)
    stmt = visible(select(Tour.provider_id, LISTED_PRICE, Tour.duration_days)).where(
        Tour.destination_id == tour.destination_id,
        Tour.category_id == tour.category_id,
        Tour.duration_days >= shortest,
        Tour.provider_id != tour.provider_id,
    )
    if longest is not None:
        stmt = stmt.where(Tour.duration_days <= longest)
    per_day: defaultdict[UUID, list[Decimal]] = defaultdict(list)
    for provider_id, price, length in await session.execute(stmt):
        assert length is not None  # filtered above
        per_day[provider_id].append(price / length)
    if len(per_day) < MIN_PROVIDERS:
        return None, len(per_day)
    middle = median(median(prices) for prices in per_day.values())
    return (middle * days).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), len(per_day)
