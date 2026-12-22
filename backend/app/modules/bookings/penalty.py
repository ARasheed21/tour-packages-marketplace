"""What it costs to cancel a booking, or not to come. One place, so that the page and the
cancellation itself always agree."""

from datetime import datetime

from app.modules.bookings.models import Booking, BookingStatus
from app.modules.cancellation.schemas import CancellationNow
from app.modules.cancellation.terms import applies_until, free_until, penalty_amount, percent_at

NO_SHOW_PERCENT = 100


def _is_free(booking: Booking) -> bool:
    """A request nobody accepted yet, or a booking whose start our team moved."""
    return booking.status is BookingStatus.pending or booking.free_cancellation


def percent_for_traveler(booking: Booking, starts_at: datetime, now: datetime) -> int:
    return 0 if _is_free(booking) else percent_at(booking.terms, starts_at, now)


def record_penalty(booking: Booking, percent: int | None) -> None:
    """None clears it: nothing is due after all."""
    booking.penalty_percent = percent
    booking.penalty_amount = (
        None if percent is None else penalty_amount(booking.total_price, percent)
    )


def cancellation_now(booking: Booking, now: datetime) -> CancellationNow | None:
    """What the traveler reads before they cancel. None when they can't."""
    if booking.status is BookingStatus.accepted:
        if now >= booking.starts_at:
            return None
    elif booking.status is not BookingStatus.pending:
        return None
    percent = percent_for_traveler(booking, booking.starts_at, now)
    return CancellationNow(
        penalty_percent=percent,
        penalty_amount=penalty_amount(booking.total_price, percent),
        applies_until=None
        if _is_free(booking)
        else applies_until(booking.terms, booking.starts_at, now),
    )


def last_free_moment(booking: Booking) -> datetime | None:
    """For an accepted booking, or a pending one once it is accepted."""
    if booking.free_cancellation:
        return booking.starts_at
    return free_until(booking.terms, booking.starts_at)
