"""Events about bookings. Recipients are the accounts' own addresses (users.email), never the
booking's contact_email."""

import uuid
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.contracts.events import (
    BookingAcceptedData,
    BookingCancelledData,
    BookingCompletedData,
    BookingCreatedData,
    BookingExpiredData,
    BookingRejectedData,
    BookingSummary,
    Recipient,
)
from app.core.outbox import publish
from app.modules.bookings.models import Booking, BookingStatus, ExpiredReason
from app.modules.providers.events import recipient_of
from app.modules.tours.models import Tour, TourDate
from app.modules.users.models import ProviderProfile, User

CancelledBy = Literal["traveler", "provider", "admin", "system"]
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


def summary_of(booking: Booking, tour: Tour, date: TourDate) -> BookingSummary:
    return BookingSummary(
        booking_id=booking.id,
        tour_id=tour.id,
        tour_title=tour.title,
        tour_date=date.date,
        travelers=booking.number_of_travelers,
        total_price=booking.total_price,
    )


async def booking_summary(session: AsyncSession, booking: Booking) -> BookingSummary:
    tour, date, _, _ = await _load(session, booking)
    return summary_of(booking, tour, date)


async def parties(session: AsyncSession, booking: Booking) -> tuple[Recipient, Recipient]:
    """(traveler, provider)."""
    _, _, traveler, provider = await _load(session, booking)
    return recipient_of(traveler), recipient_of(provider)


async def publish_booking_change(
    session: AsyncSession,
    booking: Booking,
    target: BookingStatus,
    *,
    actor_id: uuid.UUID | None,
    cause: RejectCause | None = None,
    cancelled_by: CancelledBy | None = None,
    expired_reason: ExpiredReason | None = None,
) -> None:
    """Queue the event for a booking that just reached `target`. Call it after every check
    that can fail and before the commit."""
    tour, date, traveler_user, provider_user = await _load(session, booking)
    summary = summary_of(booking, tour, date)
    traveler, provider = recipient_of(traveler_user), recipient_of(provider_user)
    S = BookingStatus
    data: (
        BookingCreatedData
        | BookingAcceptedData
        | BookingRejectedData
        | BookingExpiredData
        | BookingCancelledData
        | BookingCompletedData
    )
    if target is S.pending:
        data = BookingCreatedData(booking=summary, provider=provider)
    elif target is S.accepted:
        data = BookingAcceptedData(
            booking=summary, note=booking.provider_note, traveler=traveler, provider=provider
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
            reason="date_passed" if expired_reason is ExpiredReason.date_passed else "no_answer",
            traveler=traveler,
            provider=provider,
        )
    elif target is S.cancelled:
        if cancelled_by is None:
            if actor_id is None:
                cancelled_by = "system"
            elif actor_id == traveler_user.id:
                cancelled_by = "traveler"
            elif actor_id == provider_user.id:
                cancelled_by = "provider"
            else:
                cancelled_by = "admin"
        data = BookingCancelledData(
            booking=summary,
            reason=booking.cancellation_reason,
            cancelled_by=cancelled_by,
            traveler=traveler,
            provider=provider,
        )
    else:
        data = BookingCompletedData(booking=summary, traveler=traveler, provider=provider)
    await publish(session, data, actor_id=actor_id)
