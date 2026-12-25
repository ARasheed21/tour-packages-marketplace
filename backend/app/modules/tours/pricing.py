"""What a date costs. The only place that decides which price a traveler sees and pays: the
date's own price, or the tour's when it has none.

A tour's "from" price is the lowest one that can be booked. It is saved on the tour, so that the
public list can sort on it. Whoever changes a price, a date or its places brings it up to date.
A booking doesn't, or travelers of one tour would wait for each other."""

from collections.abc import Collection, Sequence
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import ColumnElement, ScalarSelect, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.clock import utc_now
from app.core.errors import ConflictError
from app.core.worker import Sessions
from app.modules.audit.service import record
from app.modules.tours.models import PriceChange, Tour, TourDate, TourDateStatus, TourStatus

LISTED_PRICE: ColumnElement[Decimal] = func.coalesce(Tour.from_price, Tour.price_per_person)
DATE_PRICE: ColumnElement[Decimal] = func.coalesce(TourDate.price_per_person, Tour.price_per_person)


def effective_price(tour: Tour, date: TourDate) -> Decimal | None:
    """None only while the tour is offline and has no price yet."""
    return date.price_per_person if date.price_per_person is not None else tour.price_per_person


def price_of(tour: Tour, date: TourDate) -> Decimal:
    price = effective_price(tour, date)
    assert price is not None  # a published tour is complete
    return price


def listed_price(tour: Tour) -> Decimal | None:
    """The same as LISTED_PRICE. A tour from before the "from" price shows its own."""
    return tour.from_price if tour.from_price is not None else tour.price_per_person


# --- the "from" price --------------------------------------------------------------------


def bookable(now: datetime) -> tuple[ColumnElement[bool], ...]:
    """The conditions for a date that a traveler can book now."""
    return (
        TourDate.status == TourDateStatus.open,
        TourDate.starts_at > now,
        TourDate.reserved_capacity < TourDate.capacity,
    )


def _right_from_price(now: datetime) -> ColumnElement[Decimal | None]:
    """What the "from" price of the tour in the surrounding query has to be."""
    lowest: ScalarSelect[Decimal] = (
        select(func.min(DATE_PRICE))
        .where(TourDate.tour_id == Tour.id, *bookable(now))
        .correlate(Tour)
        .scalar_subquery()
    )
    return func.coalesce(lowest, Tour.price_per_person)


async def refresh_from_price(session: AsyncSession, tour: Tour, now: datetime) -> None:
    """The caller holds the tour's full lock, and commits."""
    await session.flush()
    tour.from_price = await session.scalar(select(_right_from_price(now)).where(Tour.id == tour.id))


async def refresh_from_prices(sessions: Sessions, now: datetime, batch: int = 200) -> int:
    """Corrects the live tours whose cheapest date sold out, started or got places back. Returns
    how many. A tour that a booking or an edit holds has its turn in the next run."""
    wrong = (
        select(Tour.id)
        .where(
            Tour.status == TourStatus.published,
            Tour.from_price.is_distinct_from(_right_from_price(now)),
        )
        .order_by(Tour.id)
        .limit(batch)
        .with_for_update(of=Tour, skip_locked=True)
    )
    async with sessions() as session, session.begin():
        ids = (await session.scalars(wrong)).all()
        if ids:
            # Counted again under the locks. Nobody edited the tour, so it keeps its updated_at.
            await session.execute(
                update(Tour)
                .where(Tour.id.in_(ids))
                .values(from_price=_right_from_price(now), updated_at=Tour.updated_at)
                .execution_options(synchronize_session=False)
            )
    return len(ids)


async def with_different_prices(
    session: AsyncSession, tour_ids: Collection[UUID], now: datetime
) -> set[UUID]:
    """Those of the tours whose dates that can be booked don't all cost what the list shows. That
    includes a tour whose cheapest date just sold out, until its "from" price is corrected."""
    stmt = (
        select(TourDate.tour_id)
        .join(Tour, Tour.id == TourDate.tour_id)
        .where(TourDate.tour_id.in_(tour_ids), *bookable(now))
        .group_by(TourDate.tour_id, Tour.id)
        .having(
            or_(
                func.min(DATE_PRICE) < func.max(DATE_PRICE),
                func.min(DATE_PRICE) != LISTED_PRICE,
            )
        )
    )
    return set(await session.scalars(stmt)) if tour_ids else set()


# --- changing a price ----------------------------------------------------------------------


async def _log_change(
    session: AsyncSession,
    tour: Tour,
    date: TourDate | None,
    price: Decimal | None,
    actor_id: UUID,
    suggestion_id: UUID | None = None,
) -> None:
    old = (date or tour).price_per_person
    session.add(
        PriceChange(
            tour_id=tour.id,
            tour_date_id=date.id if date else None,
            old_price=old,
            new_price=price,
            actor_id=actor_id,
            suggestion_id=suggestion_id,
        )
    )
    await record(
        session,
        AuditEntry(
            actor_id=actor_id,
            action="tour_date.price_changed" if date else "tour.price_changed",
            entity_type="tour_date" if date else "tour",
            entity_id=(date or tour).id,
            changes={"price_per_person": [None if p is None else str(p) for p in (old, price)]},
            metadata={"tour_id": str(tour.id)} if date else None,
        ),
    )


async def set_tour_price(
    session: AsyncSession, tour: Tour, price: Decimal | None, actor_id: UUID
) -> bool:
    """Whether it changed. The caller holds the tour's full lock, refreshes the "from" price and
    commits."""
    if price == tour.price_per_person:
        return False
    await _log_change(session, tour, None, price, actor_id)
    tour.price_per_person = price
    return True


async def set_date_price(
    session: AsyncSession,
    tour: Tour,
    date: TourDate,
    price: Decimal | None,
    actor_id: UUID,
    suggestion_id: UUID | None = None,
) -> bool:
    """The same for a date's own price. None: it costs what the tour costs. The caller holds the
    full locks of the tour and the date."""
    if price == date.price_per_person:
        return False
    if date.starts_at <= utc_now():
        raise ConflictError("TOUR_DATE_PASSED", "This date has already started.")
    await _log_change(session, tour, date, price, actor_id, suggestion_id)
    date.price_per_person = price
    return True


# --- the log -----------------------------------------------------------------------------


async def price_log(
    session: AsyncSession, tour: Tour, since: datetime | None = None
) -> Sequence[PriceChange]:
    """The price changes of the tour and its dates, the earliest first. Loaded once for all the
    questions below, which only need the changes after the time they ask about."""
    stmt = (
        select(PriceChange)
        .where(PriceChange.tour_id == tour.id)
        .order_by(PriceChange.created_at, PriceChange.id)
    )
    if since is not None:
        stmt = stmt.where(PriceChange.created_at > since)
    return (await session.scalars(stmt)).all()


def price_at(log: Sequence[PriceChange], tour: Tour, date: TourDate, at: datetime) -> Decimal:
    """What the date cost at an earlier time, worked back from the log. For a date that is newer
    than that, what it cost at first."""
    at = max(at, date.created_at)
    later = [change for change in log if change.created_at > at]
    own = next((c.old_price for c in later if c.tour_date_id == date.id), date.price_per_person)
    if own is not None:
        return own
    # Without a price the tour was offline and couldn't be booked. Then the next price counts.
    for change in later:
        if change.tour_date_id is None and change.old_price is not None:
            return change.old_price
    assert tour.price_per_person is not None
    return tour.price_per_person


def last_change(log: Sequence[PriceChange], date: TourDate) -> datetime | None:
    """When the price of this date last changed. The tour's changes count while the date has no
    price of its own."""
    ids = {date.id} if date.price_per_person is not None else {date.id, None}
    return max((c.created_at for c in log if c.tour_date_id in ids), default=None)
