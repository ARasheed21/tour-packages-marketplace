"""Booking lifecycle rules (design doc §8). Every status change goes through this table."""

import datetime as dt
from enum import StrEnum

from app.core.errors import ConflictError
from app.modules.bookings.models import BookingStatus

S = BookingStatus


class BookingAction(StrEnum):
    accept = "accept"  # a booking that is paid online then waits for its payment
    confirm_payment = "confirm_payment"  # the system: the money has arrived
    payment_timeout = "payment_timeout"  # the system: not paid in time
    reject = "reject"
    cancel = "cancel"
    provider_cancel = "provider_cancel"  # an accepted booking; a waiting request is rejected
    complete = "complete"
    expire = "expire"  # nobody answered in time: the system closes the request
    auto_complete = "auto_complete"  # the system, some days after the tour ended
    no_show = "no_show"  # the traveler didn't come
    correct_to_completed = "correct_to_completed"  # an admin: it was a no-show by mistake
    correct_to_no_show = "correct_to_no_show"  # an admin: it was completed by mistake


_TRANSITIONS: dict[BookingAction, tuple[frozenset[BookingStatus], BookingStatus]] = {
    BookingAction.accept: (frozenset({S.pending}), S.accepted),
    BookingAction.confirm_payment: (frozenset({S.awaiting_payment}), S.accepted),
    BookingAction.payment_timeout: (frozenset({S.awaiting_payment}), S.expired),
    BookingAction.reject: (frozenset({S.pending}), S.rejected),
    BookingAction.cancel: (
        frozenset({S.pending, S.awaiting_payment, S.accepted}),
        S.cancelled,
    ),
    BookingAction.provider_cancel: (
        frozenset({S.awaiting_payment, S.accepted}),
        S.cancelled,
    ),
    BookingAction.complete: (frozenset({S.accepted}), S.completed),
    BookingAction.expire: (frozenset({S.pending}), S.expired),
    BookingAction.auto_complete: (frozenset({S.accepted}), S.completed),
    BookingAction.no_show: (frozenset({S.accepted}), S.no_show),
    BookingAction.correct_to_completed: (frozenset({S.no_show}), S.completed),
    BookingAction.correct_to_no_show: (frozenset({S.completed}), S.no_show),
}

# Actions that close a booking after its tour, and the corrections between those two ends.
CLOSING_ACTIONS = frozenset(
    {BookingAction.complete, BookingAction.auto_complete, BookingAction.no_show}
)
CORRECTIONS = frozenset({BookingAction.correct_to_completed, BookingAction.correct_to_no_show})


# Bookings that keep their travelers' places on the date. Past dates no longer matter, but the
# count stays truthful. Leaving this set releases the places.
_HOLDS_PLACES = frozenset({S.pending, S.awaiting_payment, S.accepted, S.completed, S.no_show})
# Bookings that can still take place, or are about to. Whatever happens to their date concerns
# them: a start that moves, an edit that is refused.
OPEN_STATUSES = (S.pending, S.awaiting_payment, S.accepted)
# Requests of a traveler that hold places without being certain.
UNCERTAIN_STATUSES = (S.pending, S.awaiting_payment)
# Bookings that count in the tour's booking_count. One that isn't paid yet doesn't.
_COUNTS_AS_BOOKING = frozenset({S.accepted, S.completed, S.no_show})


def holds_places(status: BookingStatus) -> bool:
    return status in _HOLDS_PLACES


def counts_as_booking(status: BookingStatus) -> bool:
    return status in _COUNTS_AS_BOOKING


def releases_places(previous: BookingStatus, target: BookingStatus) -> bool:
    """Whether moving from previous to target gives the travelers' places back to the date."""
    return holds_places(previous) and not holds_places(target)


def next_status(
    current: BookingStatus, action: BookingAction, *, pay_first: bool = False
) -> BookingStatus:
    """pay_first: the booking is paid online, so accepting it asks for the payment."""
    allowed_from, target = _TRANSITIONS[action]
    if current not in allowed_from:
        raise ConflictError(
            "INVALID_STATE_TRANSITION",
            f"Cannot {action.value} a booking that is {current.value}.",
            {"from": current.value, "action": action.value},
        )
    if action is BookingAction.accept and pay_first:
        return S.awaiting_payment
    return target


def auto_complete_at(ends_at: dt.datetime, after_days: int) -> dt.datetime:
    """When an accepted booking completes by itself, unless someone acts or objects first."""
    return ends_at + dt.timedelta(days=after_days)


# A traveler can report a problem this long after a booking was closed. Not longer than the
# shortest wait before a payout of real money, so a report always comes in time to stop one.
REPORT_DAYS = 14
