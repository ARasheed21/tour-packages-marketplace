"""What a date costs. The only place that decides which price a traveler sees and pays: the
date's own price, or the tour's when it has none.

A tour's "from" price is the lowest one that can be booked. It is saved on the tour, so that the
public list can sort on it. Whoever changes a price, a date or its places brings it up to date.
A booking doesn't, or travelers of one tour would wait for each other."""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ColumnElement, ScalarSelect, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tours.models import PriceChange, Tour, TourDate, TourDateStatus

LISTED_PRICE: ColumnElement[Decimal] = func.coalesce(Tour.from_price, Tour.price_per_person)
DATE_PRICE: ColumnElement[Decimal] = func.coalesce(TourDate.price_per_person, Tour.price_per_person)


def price_of(tour: Tour, date: TourDate) -> Decimal:
    price = date.price_per_person if date.price_per_person is not None else tour.price_per_person
    assert price is not None  # a published tour is complete
    return price


def listed_price(tour: Tour) -> Decimal | None:
    """The same as LISTED_PRICE. A tour from before the "from" price shows its own."""
    return tour.from_price if tour.from_price is not None else tour.price_per_person


# --- the "from" price --------------------------------------------------------------------


def _right_from_price(now: datetime) -> ColumnElement[Decimal | None]:
    """What the "from" price of the tour in the surrounding query has to be."""
    lowest: ScalarSelect[Decimal] = (
        select(func.min(DATE_PRICE))
        .where(
            TourDate.tour_id == Tour.id,
            TourDate.status == TourDateStatus.open,
            TourDate.starts_at > now,
            TourDate.reserved_capacity < TourDate.capacity,
        )
        .correlate(Tour)
        .scalar_subquery()
    )
    return func.coalesce(lowest, Tour.price_per_person)


async def refresh_from_price(session: AsyncSession, tour: Tour, now: datetime) -> None:
    """The caller holds the tour's full lock, and commits."""
    await session.flush()
    tour.from_price = await session.scalar(select(_right_from_price(now)).where(Tour.id == tour.id))


# --- the log -----------------------------------------------------------------------------


async def _changes_after(
    session: AsyncSession, tour: Tour, date: TourDate | None, at: datetime
) -> Sequence[PriceChange]:
    """Changes of the date's own price, or of the tour's with None. The earliest first."""
    of_date = PriceChange.tour_date_id == date.id if date else PriceChange.tour_date_id.is_(None)
    stmt = (
        select(PriceChange)
        .where(PriceChange.tour_id == tour.id, of_date, PriceChange.created_at > at)
        .order_by(PriceChange.created_at)
    )
    return (await session.scalars(stmt)).all()


async def price_at(session: AsyncSession, tour: Tour, date: TourDate, at: datetime) -> Decimal:
    """What the date cost at an earlier time, worked back from the log. For a date that is newer
    than that, what it cost at first."""
    at = max(at, date.created_at)
    changes = await _changes_after(session, tour, date, at)
    own = changes[0].old_price if changes else date.price_per_person
    if own is not None:
        return own
    # Without a price the tour was offline and couldn't be booked. Then the next price counts.
    for change in await _changes_after(session, tour, None, at):
        if change.old_price is not None:
            return change.old_price
    assert tour.price_per_person is not None
    return tour.price_per_person


async def last_change(session: AsyncSession, tour: Tour, date: TourDate) -> datetime | None:
    """When the price of this date last changed. The tour's changes count while the date has no
    price of its own."""
    ours = PriceChange.tour_date_id == date.id
    if date.price_per_person is None:
        ours |= PriceChange.tour_date_id.is_(None)
    stmt = select(func.max(PriceChange.created_at)).where(PriceChange.tour_id == tour.id, ours)
    return await session.scalar(stmt)
