"""What people are told about bookings by email.

Only ever sent to the address of an account. The contact address on a booking is whatever the
traveler typed, so writing to it would let anyone send emails to strangers."""

import uuid
from collections.abc import Sequence

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email import Email
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.repository import BookingRepository
from app.modules.users.models import ProviderProfile, User

log = structlog.get_logger()


def _summary(booking: Booking) -> str:
    return (
        f"Tour: {booking.tour.title}\n"
        f"Date: {booking.tour_date.date:%d %B %Y}\n"
        f"Travelers: {booking.number_of_travelers}"
    )


async def _provider_address(session: AsyncSession, booking: Booking) -> str:
    stmt = (
        select(User.email)
        .join(ProviderProfile, ProviderProfile.user_id == User.id)
        .where(ProviderProfile.id == booking.tour.provider_id)
    )
    return (await session.execute(stmt)).scalar_one()


async def request_email(session: AsyncSession, booking: Booking) -> Email:
    """To the provider. Without the traveler's contact details: those come with accepting."""
    return Email(
        to=await _provider_address(session, booking),
        subject="New booking request",
        body=f"You have a new booking request.\n\n{_summary(booking)}\n\n"
        "Please accept or reject it soon. Requests that stay unanswered are closed.",
    )


def answer_email(booking: Booking) -> Email:
    """To the traveler, once their request was accepted or rejected."""
    accepted = booking.status is BookingStatus.accepted
    answer = "accepted" if accepted else "not accepted"
    note = f"\n\nMessage: {booking.provider_note}" if booking.provider_note else ""
    return Email(
        to=booking.traveler.email,
        subject=f"Your booking request was {answer}",
        body=f"Your booking request was {answer}.\n\n{_summary(booking)}{note}",
    )


def _reason(booking: Booking) -> str:
    return f"\n\nReason: {booking.cancellation_reason}" if booking.cancellation_reason else ""


def cancelled_email_to_traveler(booking: Booking) -> Email:
    """When somebody else cancelled their booking."""
    return Email(
        to=booking.traveler.email,
        subject="Your booking was cancelled",
        body=f"Our team cancelled your booking.\n\n{_summary(booking)}{_reason(booking)}",
    )


async def cancelled_email_to_provider(session: AsyncSession, booking: Booking) -> Email:
    """When somebody else cancelled a booking of their tour. Without the traveler's name."""
    return Email(
        to=await _provider_address(session, booking),
        subject="A booking was cancelled",
        body=f"A booking of your tour was cancelled.\n\n{_summary(booking)}{_reason(booking)}"
        "\n\nThe places are free again.",
    )


async def emails_about_closed(
    session: AsyncSession, booking_ids: Sequence[uuid.UUID]
) -> list[Email]:
    """For requests a suspension closed: to whoever waited for the suspended side.

    Call it after the commit. What was decided stands, so trouble here is only logged."""
    repo = BookingRepository(session)
    emails = []
    try:
        for booking_id in booking_ids:
            booking = await repo.get(booking_id)
            if booking is None:
                continue
            if booking.status is BookingStatus.cancelled:  # the traveler's side ended it
                emails.append(await cancelled_email_to_provider(session, booking))
            else:
                emails.append(answer_email(booking))
    except Exception as exc:
        await session.rollback()
        log.error("booking_emails_failed", count=len(booking_ids), exc_info=exc)
    return emails
