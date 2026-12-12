"""Booking lifecycle rules (design doc §8). Every status change goes through this table."""

import datetime as dt
from enum import StrEnum

from app.core.errors import ConflictError
from app.modules.bookings.models import BookingStatus

S = BookingStatus


class BookingAction(StrEnum):
    accept = "accept"
    reject = "reject"
    cancel = "cancel"
    complete = "complete"
    expire = "expire"  # nobody answered in time


_TRANSITIONS: dict[BookingAction, tuple[frozenset[BookingStatus], BookingStatus]] = {
    BookingAction.accept: (frozenset({S.pending}), S.accepted),
    BookingAction.reject: (frozenset({S.pending}), S.rejected),
    BookingAction.cancel: (frozenset({S.pending, S.accepted}), S.cancelled),
    BookingAction.complete: (frozenset({S.accepted}), S.completed),
    BookingAction.expire: (frozenset({S.pending}), S.rejected),
}


def next_status(current: BookingStatus, action: BookingAction) -> BookingStatus:
    allowed_from, target = _TRANSITIONS[action]
    if current not in allowed_from:
        raise ConflictError(
            "INVALID_STATE_TRANSITION",
            f"Cannot {action.value} a booking that is {current.value}.",
            {"from": current.value, "action": action.value},
        )
    return target


def cancellation_deadline(date: dt.date, cutoff_hours: int) -> dt.datetime:
    """The last moment a traveler can cancel an accepted booking. Tour dates start at 00:00 UTC."""
    return dt.datetime.combine(date, dt.time(), dt.UTC) - dt.timedelta(hours=cutoff_hours)
