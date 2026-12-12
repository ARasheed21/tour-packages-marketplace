import uuid
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.errors import ConflictError
from app.modules.audit.service import record_audit
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.repository import BookingRepository
from app.modules.bookings.states import BookingAction, cancellation_deadline, next_status
from app.modules.tours.models import TourDate

S = BookingStatus


def _check_dates(
    booking: Booking, date: TourDate, action: BookingAction, *, enforce_cutoff: bool
) -> None:
    now = utc_now()
    if action is BookingAction.accept and date.date < now.date():
        raise ConflictError("TOUR_DATE_PASSED", "The date of this booking has already passed.")
    if action is BookingAction.complete and date.date > now.date():
        raise ConflictError(
            "TOUR_DATE_NOT_REACHED", "A booking can be completed from its tour date on."
        )
    if action is BookingAction.cancel and enforce_cutoff and booking.status is S.accepted:
        deadline = cancellation_deadline(date.date)
        if now > deadline:
            raise ConflictError(
                "CANCELLATION_WINDOW_CLOSED",
                "Accepted bookings can be cancelled until 24 hours before the tour date.",
                {"deadline": deadline.strftime("%Y-%m-%dT%H:%M:%SZ")},
            )


async def apply_action(
    session: AsyncSession,
    booking: Booking,
    action: BookingAction,
    *,
    actor_id: uuid.UUID,
    request: Request | None,
    note: str | None = None,
    reason: str | None = None,
    enforce_cutoff: bool = False,
) -> None:
    """Move a booking to its next status, with everything that follows from it.

    Takes the tour, date and booking locks itself, so the booking passed in may be stale.
    The caller has checked who may do this, and commits."""
    tour, date, booking = await BookingRepository(session).lock_for_change(booking)
    previous = booking.status
    target = next_status(previous, action)
    _check_dates(booking, date, action, enforce_cutoff=enforce_cutoff)

    booking.status = target
    if target in (S.rejected, S.cancelled):
        date.reserved_capacity -= booking.number_of_travelers
    if target is S.accepted:
        tour.booking_count += 1
    elif target is S.cancelled and previous is S.accepted:
        tour.booking_count -= 1
    if target is S.cancelled:
        booking.cancelled_at = utc_now()
        booking.cancellation_reason = reason
    elif note is not None:
        booking.provider_note = note

    metadata: dict[str, Any] = {"from": previous.value, "to": target.value}
    metadata |= {k: v for k, v in (("note", note), ("reason", reason)) if v is not None}
    await record_audit(
        session,
        actor_id=actor_id,
        action=f"booking.{target.value}",
        entity_type="booking",
        entity_id=booking.id,
        metadata=metadata,
        request=request,
    )
