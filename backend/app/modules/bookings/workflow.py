import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.contracts.payments import Closing, Money
from app.core.clock import utc_now
from app.core.errors import ConflictError
from app.modules.audit.service import record
from app.modules.bookings.events import publish_booking_change
from app.modules.bookings.models import (
    Booking,
    BookingStatus,
    CancelledBy,
    CompletedBy,
    ExpiredReason,
)
from app.modules.bookings.penalty import NO_SHOW_PERCENT, percent_for_traveler, record_penalty
from app.modules.bookings.repository import BookingRepository
from app.modules.bookings.states import (
    CLOSING_ACTIONS,
    CORRECTIONS,
    BookingAction,
    auto_complete_at,
    counts_as_booking,
    next_status,
    releases_places,
)
from app.modules.cancellation.terms import penalty_amount
from app.modules.payments import api as payments_api
from app.modules.reviews.models import Review
from app.modules.settings.schemas import PlatformSettings
from app.modules.settings.service import load_settings
from app.modules.tours.models import TourDate

S = BookingStatus

PAYMENT_REFERENCE = "booking"  # what the payments module calls a booking

_PROVIDER_UNAVAILABLE = "This provider is no longer available, so the request was closed."


def _held() -> ConflictError:
    return ConflictError(
        "COMPLETION_HELD",
        "The traveler reported a problem with this booking. Our team will look at it.",
    )


def _check_dates(
    date: TourDate,
    action: BookingAction,
    after_days: int | None,
    now: datetime,
    by: CompletedBy | None,
) -> None:
    if action is BookingAction.accept and now >= date.starts_at:
        raise ConflictError("TOUR_DATE_PASSED", "The tour of this booking has already started.")
    if action in (BookingAction.complete, BookingAction.no_show) and now < date.starts_at:
        raise ConflictError(
            "TOUR_NOT_STARTED", "A booking can be closed once its tour has started."
        )
    # An admin may decide earlier, such as after a problem report.
    if action is BookingAction.complete and by is not CompletedBy.admin and now < date.ends_at:
        raise ConflictError("TOUR_NOT_ENDED", "A booking can be completed once its tour has ended.")
    if action is BookingAction.auto_complete and (
        after_days is None or now < auto_complete_at(date.ends_at, after_days)
    ):
        raise ConflictError(
            "INVALID_STATE_TRANSITION", "This booking doesn't complete by itself yet."
        )


def _penalty_for_cancelling(
    booking: Booking,
    date: TourDate,
    cancelled_by: CancelledBy,
    confirmed_penalty: Decimal,
    now: datetime,
) -> int:
    """The percentage that is due. Only a traveler ever owes one, and only the one they saw."""
    if cancelled_by not in (CancelledBy.traveler, CancelledBy.provider):
        return 0
    if booking.status is S.accepted and now >= date.starts_at:
        raise ConflictError(
            "CANCELLATION_WINDOW_CLOSED",
            "The tour has started, so this booking can't be cancelled any more.",
            {"deadline": date.starts_at.strftime("%Y-%m-%dT%H:%M:%SZ")},
        )
    if cancelled_by is CancelledBy.provider:
        return 0
    percent = percent_for_traveler(booking, date.starts_at, now)
    amount = penalty_amount(booking.total_price, percent)
    if amount != confirmed_penalty:
        raise ConflictError(
            "CANCELLATION_PENALTY_CHANGED",
            "The penalty for cancelling is different now. Look at it before you cancel.",
            {"penalty_percent": percent, "penalty_amount": str(amount)},
        )
    return percent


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
    cancelled_by: CancelledBy | None = None,
    confirmed_penalty: Decimal = Decimal(0),
    expired_reason: ExpiredReason | None = None,
    by: CompletedBy | None = None,
    after_days: int | None = None,
    release_hold: bool = False,
    paid: Money | None = None,
) -> None:
    """Move a booking to its next status, with everything that follows from it.

    Takes the tour, date and booking locks itself, so the booking passed in may be stale.
    cancelled_by says who cancels, and is needed for cancel. A traveler and a provider can cancel
    until the start, a traveler only with confirmed_penalty, the amount they were shown.
    expired_reason says why the system expired a request (default: no_answer).
    by says who closes a booking after its tour (completed, no-show, corrections).
    after_days is the auto-complete setting, needed for auto_complete.
    paid is what the traveler paid online, needed for confirm_payment.
    release_hold ends a traveler's problem report: an admin has dealt with it.
    The caller has checked who may do this, and commits."""
    tour, date, booking = await BookingRepository(session).lock_for_change(booking)
    previous = booking.status
    target = next_status(previous, action, pay_first=booking.payment_required)
    now = utc_now()
    _check_dates(date, action, after_days, now, by)
    penalty: int | None = NO_SHOW_PERCENT if target is S.no_show else None
    if target is S.cancelled:
        assert cancelled_by is not None
        penalty = _penalty_for_cancelling(booking, date, cancelled_by, confirmed_penalty, now)
    held = booking.completion_held_at is not None
    if (
        held
        and not release_hold
        and action in (BookingAction.complete, BookingAction.auto_complete)
    ):
        raise _held()
    if action is BookingAction.correct_to_no_show and await _has_review(session, booking):
        raise ConflictError(
            "REVIEW_EXISTS_FOR_BOOKING",
            "The traveler has reviewed this tour, so it can't become a no-show.",
        )

    if target is S.awaiting_payment:  # before the status: the database wants both together
        hours = (await load_settings(session)).payment_window_hours
        booking.payment_due_at = min(now + timedelta(hours=hours), date.starts_at)
    booking.status = target
    if releases_places(previous, target):
        date.reserved_capacity -= booking.number_of_travelers
    tour.booking_count += counts_as_booking(target) - counts_as_booking(previous)
    if target is S.cancelled:
        booking.cancelled_at = now
        booking.cancelled_by = cancelled_by.value if cancelled_by else None
        booking.cancellation_reason = reason
    elif note is not None:
        booking.provider_note = note
    if target is S.expired:
        if action is BookingAction.payment_timeout:
            expired_reason = ExpiredReason.payment_timeout
        expired_reason = expired_reason or ExpiredReason.no_answer
        booking.expired_reason = expired_reason.value
    if action in CLOSING_ACTIONS or action in CORRECTIONS:
        if by is None:
            by = CompletedBy.system if actor_id is None else CompletedBy.provider
        booking.completed_by = by.value
        if action in CLOSING_ACTIONS:  # a correction keeps the moment it was first closed
            booking.completed_at = now
    record_penalty(booking, penalty)
    changes: dict[str, list[str | bool | None]] = {"status": [previous.value, target.value]}
    if held and release_hold:
        booking.completion_held_at = None
        booking.completion_hold_note = None
        changes["held"] = [True, False]

    await record(
        session,
        AuditEntry(
            actor_id=actor_id,
            action="booking.corrected" if action in CORRECTIONS else f"booking.{target.value}",
            entity_type="booking",
            entity_id=booking.id,
            changes=changes,
            # Not the note or reason: people type phone numbers there. Both are on the booking.
            reason=audit_reason,
            metadata=_audit_facts(booking),
        ),
    )
    refund: Money | None = None
    if target is S.cancelled and booking.payment_required:
        # In this transaction, so a cancelled booking never keeps money it shouldn't.
        refund = await payments_api.settle(
            session,
            PAYMENT_REFERENCE,
            booking.id,
            int((booking.penalty_amount or 0) * 100),
            actor_id=actor_id,
        )
    if booking.payment_required and (closing := closing_of(booking, await load_settings(session))):
        # And from here on, what stays belongs to the provider and the platform.
        await payments_api.close(session, PAYMENT_REFERENCE, booking.id, closing)
    # After every check above, so a refused action leaves no event behind.
    await publish_booking_change(
        session,
        booking,
        target,
        actor_id=actor_id,
        expired_reason=expired_reason,
        paid=paid,
        # It is only ever accepted once it is paid.
        paid_online=booking.payment_required and counts_as_booking(previous),
        refund=refund,
    )


def closing_of(booking: Booking, settings: PlatformSettings) -> Closing | None:
    """How a booking ended, for the money of it. None while it is open, or if it never was."""
    days = settings.payout_wait_days
    if booking.status is S.cancelled:
        assert booking.cancelled_at is not None  # the database checks it
        penalty = int((booking.penalty_amount or 0) * 100)
        return Closing(at=booking.cancelled_at, penalty_minor=penalty, wait_days=days)
    if booking.status in (S.completed, S.no_show):
        assert booking.completed_at is not None
        return Closing(at=booking.completed_at, penalty_minor=None, wait_days=days)
    return None


def _audit_facts(booking: Booking) -> dict[str, Any] | None:
    if booking.penalty_percent is None:
        return None
    who = {"cancelled_by": booking.cancelled_by} if booking.cancelled_by else {}
    return who | {
        "penalty_percent": booking.penalty_percent,
        "penalty_amount": str(booking.penalty_amount),
    }


async def _has_review(session: AsyncSession, booking: Booking) -> bool:
    stmt = select(Review.id).where(Review.booking_id == booking.id).limit(1)
    return (await session.execute(stmt)).first() is not None


async def close_open_of_provider(
    session: AsyncSession,
    provider_id: uuid.UUID,
    *,
    actor_id: uuid.UUID,
    request: Request | None,
) -> list[uuid.UUID]:
    """Close what a suspended provider can no longer answer, or be paid for: waiting requests
    are rejected, and accepted ones that aren't paid yet are cancelled. The caller commits.

    Call it after their tours are offline and the provider row is locked, so no new
    request can appear. Accepted (and paid) bookings stay for an admin to resolve."""
    dates, bookings = await BookingRepository(session).lock_uncertain_of_provider(provider_id)
    now = utc_now()
    for booking in bookings:
        previous = booking.status
        target = S.rejected if previous is S.pending else S.cancelled
        booking.status = target
        if target is S.rejected:
            booking.provider_note = _PROVIDER_UNAVAILABLE
        else:
            booking.cancelled_at = now
            # Not `system`: that one stands for the traveler's own suspension, which the
            # traveler isn't told about. This one they have to hear.
            booking.cancelled_by = CancelledBy.admin.value
            booking.cancellation_reason = _PROVIDER_UNAVAILABLE
            record_penalty(booking, 0)
        if releases_places(previous, target):
            dates[booking.tour_date_id].reserved_capacity -= booking.number_of_travelers
        await record(
            session,
            AuditEntry(
                actor_id=actor_id,
                action=f"booking.{target.value}",
                entity_type="booking",
                entity_id=booking.id,
                changes={"status": [previous.value, target.value]},
                reason="provider_suspended",
            ),
        )
        await publish_booking_change(
            session, booking, target, actor_id=actor_id, cause="provider_unavailable"
        )
    return [booking.id for booking in bookings]
