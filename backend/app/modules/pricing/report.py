"""What became of the price suggestions, for admins. It shows what happened next, not what a
suggestion caused: a price often goes up because a date already sells well.

Bookings count from the moment the traveler asked, if the provider accepted them in the end. Both
sides of a comparison are about the same suggestions, those whose time afterwards is over."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import Row, and_, case, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.states import counts_as_booking
from app.modules.pricing.models import DismissReason, PriceSuggestion, SuggestionStatus
from app.modules.pricing.schemas import (
    PriceDismissReasonCount,
    PriceReasonCounts,
    PriceResultOut,
    PriceSuggestionCounts,
    PricingReportOut,
)
from app.modules.tours.models import TourDate

WINDOW = timedelta(days=14)  # compared before and after an answer
MIN_RESULTS = 20  # fewer say nothing: no averages
SOLD = [status for status in BookingStatus if counts_as_booking(status)]
ANSWERS: tuple[Literal["used", "dismissed"], ...] = ("used", "dismissed")
DIRECTIONS: tuple[Literal["raise", "cut"], ...] = ("raise", "cut")

P = PriceSuggestion
RAISED = P.suggested_price > P.current_price


async def report(session: AsyncSession, now: datetime, days: int) -> PricingReportOut:
    """The suggestions made in the last `days` days."""
    since = now - timedelta(days=days)
    windows = {(r.status, r.raised): r for r in await _windows(session, since, now)}
    past = {(r.status, r.raised): r for r in await _past_dates(session, since, now)}
    return PricingReportOut(
        days=days,
        min_results=MIN_RESULTS,
        counts=await _counts(session, since, now),
        dismiss_reasons=await _dismiss_reasons(session, since),
        reasons=await _reasons(session, since, now),
        results=[
            _result(answer, direction, windows.get(key), past.get(key))
            for answer in ANSWERS
            for direction in DIRECTIONS
            for key in [(answer, direction == "raise")]
        ],
    )


def _by_status(now: datetime) -> list[ColumnElement[int]]:
    """One count for each status. An open one that ended is expired, also while the scheduled run
    hasn't been there yet."""
    ended = and_(P.status == SuggestionStatus.open, P.expires_at <= now)
    status = case((ended, SuggestionStatus.expired.value), else_=P.status)
    return [func.count().filter(status == one.value).label(one.value) for one in SuggestionStatus]


async def _counts(session: AsyncSession, since: datetime, now: datetime) -> PriceSuggestionCounts:
    row = (await session.execute(select(*_by_status(now)).where(P.created_at >= since))).one()
    return PriceSuggestionCounts.model_validate(row)


async def _dismiss_reasons(session: AsyncSession, since: datetime) -> list[PriceDismissReasonCount]:
    count = func.count()
    stmt = (
        select(P.dismiss_reason, count)
        .where(P.created_at >= since, P.status == SuggestionStatus.dismissed)
        .group_by(P.dismiss_reason)
        .order_by(count.desc(), P.dismiss_reason)
    )
    return [
        PriceDismissReasonCount(reason=reason and DismissReason(reason), suggestions=suggestions)
        for reason, suggestions in await session.execute(stmt)
    ]


async def _reasons(
    session: AsyncSession, since: datetime, now: datetime
) -> list[PriceReasonCounts]:
    """A suggestion counts under each of its reasons."""
    each = func.jsonb_array_elements(P.reasons).table_valued("value").render_derived()
    code: ColumnElement[str] = each.c.value.op("->>")("code")
    stmt = (
        select(code.label("code"), *_by_status(now))
        .select_from(P)
        .join(each, literal_column("true"))
        .where(P.created_at >= since)
        .group_by(literal_column("1"))
        .order_by(func.count().desc(), literal_column("1"))
    )
    return [PriceReasonCounts.model_validate(row) for row in await session.execute(stmt)]


async def _windows(session: AsyncSession, since: datetime, now: datetime) -> Sequence[Row[Any]]:
    """Bookings and days, before and after the answer, added up."""
    # A date can't sell before it exists, or once it has started.
    # The two clocks aren't the same: made just before the answer can look like just after it.
    first = func.least(func.greatest(P.answered_at - WINDOW, TourDate.created_at), P.answered_at)
    last = func.least(P.answered_at + WINDOW, TourDate.starts_at)
    before = func.count(Booking.id).filter(Booking.created_at < P.answered_at)
    after = func.count(Booking.id).filter(Booking.created_at >= P.answered_at)
    each = (
        select(
            P.status,
            RAISED.label("raised"),
            before.label("before"),
            after.label("after"),
            _days(P.answered_at - first).label("days_before"),
            _days(last - P.answered_at).label("days_after"),
        )
        .join(TourDate, TourDate.id == P.tour_date_id)
        .outerjoin(
            Booking,
            and_(
                Booking.tour_date_id == P.tour_date_id,
                Booking.status.in_(SOLD),
                Booking.created_at >= first,
                Booking.created_at < last,
            ),
        )
        # Our team can move a start to before the answer: then there is no time after it.
        .where(P.created_at >= since, P.status.in_(ANSWERS), last <= now, last > P.answered_at)
        .group_by(P.id, TourDate.id)
        .subquery()
    )
    stmt = select(
        each.c.status,
        each.c.raised,
        func.count().label("suggestions"),
        (func.sum(each.c.before) / func.nullif(func.sum(each.c.days_before), 0)).label("before"),
        (func.sum(each.c.after) / func.nullif(func.sum(each.c.days_after), 0)).label("after"),
    ).group_by(each.c.status, each.c.raised)
    return (await session.execute(stmt)).all()


def _days(length: ColumnElement[Any]) -> ColumnElement[Any]:
    return func.extract("epoch", length) / 86_400


async def _past_dates(session: AsyncSession, since: datetime, now: datetime) -> Sequence[Row[Any]]:
    """How full the dates were in the end. One with two answers of a kind counts once."""
    dates = (
        select(P.status, RAISED.label("raised"), P.tour_date_id, TourDate.capacity)
        .join(TourDate, TourDate.id == P.tour_date_id)
        .where(P.created_at >= since, P.status.in_(ANSWERS), TourDate.starts_at <= now)
        .distinct()
        .subquery()
    )
    sold = (
        select(func.coalesce(func.sum(Booking.number_of_travelers), 0))
        .where(Booking.tour_date_id == dates.c.tour_date_id, Booking.status.in_(SOLD))
        .scalar_subquery()
    )
    stmt = select(
        dates.c.status,
        dates.c.raised,
        func.count().label("dates"),
        (func.sum(sold) / func.sum(dates.c.capacity)).label("share"),
    ).group_by(dates.c.status, dates.c.raised)
    return (await session.execute(stmt)).all()


def _result(
    answer: Literal["used", "dismissed"],
    direction: Literal["raise", "cut"],
    windows: Row[Any] | None,
    past: Row[Any] | None,
) -> PriceResultOut:
    suggestions = windows.suggestions if windows else 0
    dates = past.dates if past else 0
    compared = windows if suggestions >= MIN_RESULTS else None
    return PriceResultOut(
        answer=answer,
        direction=direction,
        suggestions=suggestions,
        bookings_per_day_before=_rounded(compared.before) if compared else None,
        bookings_per_day_after=_rounded(compared.after) if compared else None,
        past_dates=dates,
        share_sold=_rounded(past.share) if past and dates >= MIN_RESULTS else None,
    )


def _rounded(value: Any) -> float | None:
    return None if value is None else round(float(value), 4)
