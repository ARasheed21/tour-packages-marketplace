"""Whether the stored counts are what the bookings say: the places taken on each date, and the
bookings of each tour. Every change of a booking moves them along, so a difference is a bug, and
it sells places that are gone or refuses ones that are free."""

import uuid
from collections.abc import Sequence

import structlog
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.alerts import ErrorAlerts
from app.core.worker import Sessions
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.states import counts_as_booking, holds_places
from app.modules.tours.models import Tour, TourDate

log = structlog.get_logger()

LIMIT = 100


def _dates() -> Select[uuid.UUID]:
    held = (
        select(Booking.tour_date_id, func.sum(Booking.number_of_travelers).label("places"))
        .where(Booking.status.in_([s for s in BookingStatus if holds_places(s)]))
        .group_by(Booking.tour_date_id)
        .subquery()
    )
    return (
        select(TourDate.id)
        .outerjoin(held, held.c.tour_date_id == TourDate.id)
        .where(TourDate.reserved_capacity != func.coalesce(held.c.places, 0))
        .order_by(TourDate.id)
        .limit(LIMIT)
    )


def _tours() -> Select[uuid.UUID]:
    counted = (
        select(Booking.tour_id, func.count().label("bookings"))
        .where(Booking.status.in_([s for s in BookingStatus if counts_as_booking(s)]))
        .group_by(Booking.tour_id)
        .subquery()
    )
    return (
        select(Tour.id)
        .outerjoin(counted, counted.c.tour_id == Tour.id)
        .where(Tour.booking_count != func.coalesce(counted.c.bookings, 0))
        .order_by(Tour.id)
        .limit(LIMIT)
    )


async def wrong_counts(session: AsyncSession) -> tuple[Sequence[uuid.UUID], Sequence[uuid.UUID]]:
    """The dates and the tours whose count is wrong, at most 100 each. One statement each, so a
    booking that is made meanwhile is in both sides or in neither."""
    dates = (await session.scalars(_dates())).all()
    tours = (await session.scalars(_tours())).all()
    return dates, tours


async def report_wrong_counts(sessions: Sessions, alerts: ErrorAlerts) -> tuple[int, bool]:
    """How many are wrong, and whether the email about them was sent, if there had to be one."""
    async with sessions() as session:
        dates, tours = await wrong_counts(session)
    wrong = len(dates) + len(tours)
    if not wrong:
        return 0, True
    log.error(
        "counts_wrong",
        date_ids=[str(i) for i in dates[:20]],
        tour_ids=[str(i) for i in tours[:20]],
    )
    lines = [
        f"{what}: {', '.join(str(i) for i in ids[:5])}"
        for what, ids in (
            ("Dates whose taken places are wrong", dates),
            ("Tours whose number of bookings is wrong", tours),
        )
        if ids
    ]
    sent = await alerts.report(
        "counts_wrong",
        "Some booking counts are wrong",
        "\n".join(lines) + "\n\nA date with too few taken places can be sold twice. "
        "What to do: docs/runbooks/incidents.md.",
    )
    return wrong, sent
