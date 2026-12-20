import uuid

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.clock import utc_now
from app.core.errors import ConflictError
from app.modules.audit.service import record
from app.modules.bookings.events import CancelledBy, publish_booking_change
from app.modules.bookings.models import Booking, BookingStatus, ExpiredReason
from app.modules.bookings.repository import BookingRepository
from app.modules.bookings.states import (
    BookingAction,
    cancellation_deadline,
    counts_as_booking,
    next_status,
    releases_places,
)
from app.modules.tours.models import TourDate

S = BookingStatus

_PROVIDER_UNAVAILABLE = "This provider is no longer available, so the request was closed."


def _check_dates(
    booking: Booking, date: TourDate, action: BookingAction, cutoff_hours: int | None
) -> None:
    now = utc_now()
    if action is BookingAction.accept and now >= date.starts_at:
        raise ConflictError("TOUR_DATE_PASSED", "The tour of this booking has already started.")
    if action is BookingAction.complete and now < date.starts_at:
        raise ConflictError(
            "TOUR_NOT_STARTED", "A booking can be completed once its tour has started."
        )
    if action is BookingAction.cancel and cutoff_hours is not None and booking.status is S.accepted:
        deadline = cancellation_deadline(date.starts_at, cutoff_hours)
        if now > deadline:
            raise ConflictError(
                "CANCELLATION_WINDOW_CLOSED",
                f"Accepted bookings can be cancelled until {cutoff_hours} hours before the start.",
                {"deadline": deadline.strftime("%Y-%m-%dT%H:%M:%SZ")},
            )


async def apply_action(
    session: AsyncSession,
    booking: Booking,
    action: BookingAction,
    *,
    actor_id: uuid.UUID | None,
    request: Request | None,
    note: str | None = None,
    reason: str | None = None,
    audit_reason: str | None = None,
    cutoff_hours: int | None = None,
    cancelled_by: CancelledBy | None = None,
    expired_reason: ExpiredReason | None = None,
) -> None:
    """Move a booking to its next status, with everything that follows from it.

    Takes the tour, date and booking locks itself, so the booking passed in may be stale.
    With cutoff_hours, an accepted booking can only be cancelled that long before its date.
    cancelled_by overrides who the cancellation event names (default: from the actor).
    expired_reason says why the system expired a request (default: no_answer).
    The caller has checked who may do this, and commits."""
    tour, date, booking = await BookingRepository(session).lock_for_change(booking)
    previous = booking.status
    target = next_status(previous, action)
    _check_dates(booking, date, action, cutoff_hours)

    booking.status = target
    if releases_places(previous, target):
        date.reserved_capacity -= booking.number_of_travelers
    tour.booking_count += counts_as_booking(target) - counts_as_booking(previous)
    if target is S.cancelled:
        booking.cancelled_at = utc_now()
        booking.cancellation_reason = reason
    elif note is not None:
        booking.provider_note = note
    if target is S.expired:
        expired_reason = expired_reason or ExpiredReason.no_answer
        booking.expired_reason = expired_reason.value

    await record(
        session,
        AuditEntry(
            actor_id=actor_id,
            action=f"booking.{target.value}",
            entity_type="booking",
            entity_id=booking.id,
            changes={"status": [previous.value, target.value]},
            # Not the note or reason: people type phone numbers there. Both are on the booking.
            reason=audit_reason,
        ),
    )
    # After every check above, so a refused action leaves no event behind.
    await publish_booking_change(
        session,
        booking,
        target,
        actor_id=actor_id,
        cancelled_by=cancelled_by,
        expired_reason=expired_reason,
    )


async def reject_pending_of_provider(
    session: AsyncSession,
    provider_id: uuid.UUID,
    *,
    actor_id: uuid.UUID,
    request: Request | None,
) -> list[uuid.UUID]:
    """Close the requests a suspended provider can no longer answer. The caller commits.

    Call it after their tours are offline and the provider row is locked, so no new
    request can appear. Accepted bookings stay for an admin to resolve."""
    dates, bookings = await BookingRepository(session).lock_pending_of_provider(provider_id)
    for booking in bookings:
        booking.status = S.rejected
        booking.provider_note = _PROVIDER_UNAVAILABLE
        if releases_places(S.pending, S.rejected):
            dates[booking.tour_date_id].reserved_capacity -= booking.number_of_travelers
        await record(
            session,
            AuditEntry(
                actor_id=actor_id,
                action="booking.rejected",
                entity_type="booking",
                entity_id=booking.id,
                changes={"status": [S.pending.value, S.rejected.value]},
                reason="provider_suspended",
            ),
        )
        await publish_booking_change(
            session, booking, S.rejected, actor_id=actor_id, cause="provider_unavailable"
        )
    return [booking.id for booking in bookings]
