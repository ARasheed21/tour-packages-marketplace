"""The marketplace side of the notification service: who a recipient is, and the reminders
that no user action triggers."""

import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import ColumnElement, String, cast, literal, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.contracts.events import ReviewReminderDueData, TourDateApproachingData
from app.contracts.notifications import RecipientContact
from app.core.outbox import OutboxEvent, publish
from app.core.worker import Sessions
from app.modules.bookings.events import summary_of
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.providers.events import recipient_of
from app.modules.reviews.models import Review
from app.modules.tours.models import Tour, TourDate
from app.modules.users.models import ProviderProfile, User, UserStatus

REMINDER_LIMIT = 500  # per scan and tick
REMINDER_BATCH = 100  # per transaction
REVIEW_REMINDER_AFTER = timedelta(days=3)
# A processed event is deleted after 30 days (retention), and with it the dedupe key that says
# "already asked". Tours older than this are left alone, so nobody is asked twice. It also
# keeps the first run from writing to everyone who ever booked.
REVIEW_REMINDER_UNTIL = timedelta(days=30)


class UserDirectory:
    """Recipients are marketplace accounts; a recipient id is a user id as text."""

    async def resolve(self, session: AsyncSession, recipient_id: str) -> RecipientContact | None:
        try:
            user_id = uuid.UUID(recipient_id)
        except ValueError:
            return None
        user = await session.get(User, user_id)
        if user is None or user.status is UserStatus.suspended:
            return None
        return RecipientContact(user_id=recipient_id, email=user.email or None, name=user.name)


# --- reminders -------------------------------------------------------------------

_Traveler, _Provider = aliased(User), aliased(User)
_Build = Callable[[Booking, Tour, TourDate, User, User], BaseModel]


def _approaching(
    booking: Booking, tour: Tour, date: TourDate, traveler: User, provider: User
) -> BaseModel:
    return TourDateApproachingData(
        booking=summary_of(booking, tour, date),
        starts_on=date.date,
        traveler=recipient_of(traveler),
        provider=recipient_of(provider),
    )


def _review_due(
    booking: Booking, tour: Tour, date: TourDate, traveler: User, provider: User
) -> BaseModel:
    return ReviewReminderDueData(
        booking=summary_of(booking, tour, date), traveler=recipient_of(traveler)
    )


async def scan_reminders(sessions: Sessions, now: datetime, limit: int = REMINDER_LIMIT) -> int:
    """Publish the reminders that are due and return how many. Running it again, or twice at
    once, reminds nobody twice: each booking's event has a dedupe key."""
    today = now.date()
    approaching = await _scan(
        sessions,
        "TourDateApproaching",
        _approaching,
        limit,
        Booking.status == BookingStatus.accepted,
        TourDate.date == today + timedelta(days=1),
    )
    reviews = await _scan(
        sessions,
        "ReviewReminderDue",
        _review_due,
        limit,
        Booking.status == BookingStatus.completed,
        TourDate.date <= today - REVIEW_REMINDER_AFTER,
        TourDate.date >= today - REVIEW_REMINDER_UNTIL,
        _Traveler.status == UserStatus.active,  # the others cannot sign in to write one
        ~select(Review.id).where(Review.booking_id == Booking.id).exists(),
    )
    return approaching + reviews


async def _scan(
    sessions: Sessions, event: str, build: _Build, limit: int, *due: ColumnElement[bool]
) -> int:
    key = literal(f"{event}:") + cast(Booking.id, String)
    stmt = (
        select(Booking, Tour, TourDate, _Traveler, _Provider)
        .join(Tour, Tour.id == Booking.tour_id)
        .join(TourDate, TourDate.id == Booking.tour_date_id)
        .join(_Traveler, _Traveler.id == Booking.traveler_id)
        .join(ProviderProfile, ProviderProfile.id == Tour.provider_id)
        .join(_Provider, _Provider.id == ProviderProfile.user_id)
        # Leaving out what was published is what lets the next tick go on after the limit.
        .where(*due, ~select(OutboxEvent.id).where(OutboxEvent.dedupe_key == key).exists())
        .order_by(Booking.id)
        # Only the booking, the last lock in the marketplace's order: nobody cancels it between
        # this check and the commit, and a booking someone is changing waits for the next tick.
        .with_for_update(of=Booking, skip_locked=True)
    )
    seen = published = 0
    while seen < limit:
        async with sessions() as session, session.begin():
            rows = (await session.execute(stmt.limit(min(REMINDER_BATCH, limit - seen)))).all()
            for booking, tour, date, traveler, provider in rows:
                event_id = await publish(
                    session,
                    build(booking, tour, date, traveler, provider),
                    actor_id=None,
                    dedupe_key=f"{event}:{booking.id}",
                )
                published += event_id is not None
        if not rows:
            break
        seen += len(rows)
    return published
