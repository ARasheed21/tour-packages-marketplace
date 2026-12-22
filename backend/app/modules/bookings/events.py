"""Events about bookings. Recipients are the accounts' own addresses (users.email), never the
booking's contact_email."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.contracts.events import (
    BookingAcceptedData,
    BookingAwaitingPaymentData,
    BookingCancelledData,
    BookingCompletedData,
    BookingCreatedData,
    BookingExpiredData,
    BookingNoShowData,
    BookingProblemReportedData,
    BookingRefundedData,
    BookingRefundStartedData,
    BookingRejectedData,
    BookingSummary,
    Recipient,
    TourTimeChangedData,
)
from app.contracts.payments import Money, RefundReason
from app.core.outbox import publish
from app.modules.bookings.models import Booking, BookingStatus, ExpiredReason
from app.modules.bookings.states import OPEN_STATUSES
from app.modules.catalog.models import Destination
from app.modules.providers.events import recipient_of
from app.modules.tours.models import Tour, TourDate
from app.modules.users.models import ProviderProfile, User

# no_answer is not used any more: unanswered requests expire (BookingExpired).
RejectCause = Literal["provider", "provider_unavailable"]


async def _load(session: AsyncSession, booking: Booking) -> tuple[Tour, TourDate, User, User]:
    """The tour, its date and both accounts, in one query: the booking's own relationships
    are not loaded here."""
    traveler, provider = aliased(User), aliased(User)
    stmt = (
        select(Tour, TourDate, traveler, provider)
        .select_from(Booking)
        .join(Tour, Tour.id == Booking.tour_id)
        .join(TourDate, TourDate.id == Booking.tour_date_id)
        .join(traveler, traveler.id == Booking.traveler_id)
        .join(ProviderProfile, ProviderProfile.id == Tour.provider_id)
        .join(provider, provider.id == ProviderProfile.user_id)
        .where(Booking.id == booking.id)
    )
    row = (await session.execute(stmt)).one()
    return row[0], row[1], row[2], row[3]


async def _destination_slug(session: AsyncSession, tour: Tour) -> str | None:
    stmt = select(Destination.slug).where(Destination.id == tour.destination_id)
    return (await session.execute(stmt)).scalar_one_or_none()


def summary_of(booking: Booking, tour: Tour, date: TourDate) -> BookingSummary:
    return BookingSummary(
        booking_id=booking.id,
        tour_id=tour.id,
        tour_title=tour.title,
        tour_date=date.date,
        travelers=booking.number_of_travelers,
        total_price=booking.total_price,
        starts_at=date.starts_at,
        start_time=date.start_time,
        time_zone=tour.time_zone,
    )


async def booking_summary(session: AsyncSession, booking: Booking) -> BookingSummary:
    tour, date, _, _ = await _load(session, booking)
    return summary_of(booking, tour, date)


async def parties(session: AsyncSession, booking: Booking) -> tuple[Recipient, Recipient]:
    """(traveler, provider)."""
    _, _, traveler, provider = await _load(session, booking)
    return recipient_of(traveler), recipient_of(provider)


def _decimal(money: Money | None) -> Decimal | None:
    return money.amount_minor * Decimal("0.01") if money else None


async def publish_refund(
    session: AsyncSession, booking: Booking, amount: Money, reason: RefundReason, *, done: bool
) -> None:
    """Money is on its way back to the traveler, or it is there."""
    tour, date, traveler, _ = await _load(session, booking)
    kind = BookingRefundedData if done else BookingRefundStartedData
    await publish(
        session,
        kind(
            booking=summary_of(booking, tour, date),
            refund_amount=amount.amount_minor * Decimal("0.01"),
            refund_currency=amount.currency,
            refund_reason=reason.value,
            traveler=recipient_of(traveler),
        ),
        actor_id=None,  # an admin who gives money back isn't told about it, but the traveler is
    )


async def publish_booking_change(
    session: AsyncSession,
    booking: Booking,
    target: BookingStatus,
    *,
    actor_id: uuid.UUID | None,
    cause: RejectCause | None = None,
    expired_reason: ExpiredReason | None = None,
    seats_before: int | None = None,
    paid: Money | None = None,
    paid_online: bool = False,
    refund: Money | None = None,
) -> None:
    """Queue the event for a booking that just reached `target`. Call it after every check
    that can fail and before the commit."""
    tour, date, traveler_user, provider_user = await _load(session, booking)
    summary = summary_of(booking, tour, date)
    traveler, provider = recipient_of(traveler_user), recipient_of(provider_user)
    S = BookingStatus
    data: (
        BookingCreatedData
        | BookingAwaitingPaymentData
        | BookingAcceptedData
        | BookingRejectedData
        | BookingExpiredData
        | BookingCancelledData
        | BookingCompletedData
        | BookingNoShowData
    )
    if target is S.pending:
        data = BookingCreatedData(booking=summary, provider=provider, seats_before=seats_before)
    elif target is S.awaiting_payment:
        assert booking.payment_due_at is not None  # the database checks it
        data = BookingAwaitingPaymentData(
            booking=summary,
            note=booking.provider_note,
            pay_until=booking.payment_due_at,
            traveler=traveler,
            provider=provider,
        )
    elif target is S.accepted:
        data = BookingAcceptedData(
            booking=summary,
            note=booking.provider_note,
            paid_online=paid is not None,
            paid_amount=_decimal(paid),
            paid_currency=paid.currency if paid else None,
            traveler=traveler,
            provider=provider,
        )
    elif target is S.rejected:
        data = BookingRejectedData(
            booking=summary,
            note=booking.provider_note,
            cause=cause or "provider",
            traveler=traveler,
            provider=provider,
        )
    elif target is S.expired:
        data = BookingExpiredData(
            booking=summary,
            reason=(expired_reason or ExpiredReason.no_answer).value,
            traveler=traveler,
            provider=provider,
        )
    elif target is S.cancelled:
        data = BookingCancelledData(
            booking=summary,
            reason=booking.cancellation_reason,
            cancelled_by=booking.cancelled_by,  # checked by the database
            penalty_percent=booking.penalty_percent,
            penalty_amount=booking.penalty_amount,
            destination=await _destination_slug(session, tour),
            paid_online=paid_online,
            refund_amount=_decimal(refund),
            refund_currency=refund.currency if refund else None,
            traveler=traveler,
            provider=provider,
        )
    elif target is S.no_show:
        data = BookingNoShowData(
            booking=summary,
            marked_by="admin" if booking.completed_by == "admin" else "provider",
            penalty_percent=booking.penalty_percent,
            penalty_amount=booking.penalty_amount,
            paid_online=paid_online,
            traveler=traveler,
            provider=provider,
        )
    else:
        data = BookingCompletedData(
            booking=summary,
            completed_by=booking.completed_by,  # checked by the database
            traveler=traveler,
            provider=provider,
        )
    await publish(session, data, actor_id=actor_id)


async def publish_problem_reported(
    session: AsyncSession, booking: Booking, *, actor_id: uuid.UUID
) -> None:
    tour, date, traveler, provider = await _load(session, booking)
    await publish(
        session,
        BookingProblemReportedData(
            booking=summary_of(booking, tour, date),
            traveler=recipient_of(traveler),
            provider=recipient_of(provider),
        ),
        actor_id=actor_id,
    )


async def publish_tour_time_changed(
    session: AsyncSession,
    date: TourDate,
    old_starts_at: datetime,
    *,
    actor_id: uuid.UUID,
) -> int:
    """Tell every traveler with an open booking on the date that its start
    moved. Call it after the date has its new times, before the commit."""
    stmt = select(Booking).where(
        Booking.tour_date_id == date.id,
        Booking.status.in_(OPEN_STATUSES),
    )
    bookings = list((await session.execute(stmt)).scalars())
    for booking in bookings:
        tour, fresh_date, traveler, _ = await _load(session, booking)
        await publish(
            session,
            TourTimeChangedData(
                booking=summary_of(booking, tour, fresh_date),
                old_starts_at=old_starts_at,
                new_starts_at=fresh_date.starts_at,
                traveler=recipient_of(traveler),
            ),
            actor_id=actor_id,
        )
    return len(bookings)
