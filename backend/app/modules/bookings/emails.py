"""What people are told about bookings by email.

Only ever sent to the address of an account. The contact address on a booking is whatever the
traveler typed, so writing to it would let anyone send emails to strangers."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email import Email
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.users.models import ProviderProfile, User


def _summary(booking: Booking) -> str:
    return (
        f"Tour: {booking.tour.title}\n"
        f"Date: {booking.tour_date.date:%d %B %Y}\n"
        f"Travelers: {booking.number_of_travelers}"
    )


async def request_email(session: AsyncSession, booking: Booking) -> Email:
    """To the provider. Without the traveler's contact details: those come with accepting."""
    stmt = (
        select(User.email)
        .join(ProviderProfile, ProviderProfile.user_id == User.id)
        .where(ProviderProfile.id == booking.tour.provider_id)
    )
    return Email(
        to=(await session.execute(stmt)).scalar_one(),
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
