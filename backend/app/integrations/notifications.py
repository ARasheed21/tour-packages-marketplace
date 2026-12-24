"""The marketplace side of the notification service: who a recipient is, who an announcement
goes to, and the reminders that no user action triggers."""

import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel
from sqlalchemy import ColumnElement, String, cast, literal, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.contracts.events import (
    AnnouncementPublishedData,
    BookingCompletionDueData,
    BookingProblemReportedData,
    Envelope,
    PayoutProblemReportedData,
    ReviewReminderDueData,
    TourDateApproachingData,
    parse_data,
)
from app.contracts.notifications import Channel, NotificationRequest, RecipientContact
from app.core.outbox import OutboxEvent, publish
from app.core.worker import Sessions
from app.modules.bookings.events import summary_of
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.states import auto_complete_at
from app.modules.notifications.consumer import ServiceFactory
from app.modules.notifications.retention import purge
from app.modules.notifications.service import NotificationService
from app.modules.providers.events import recipient_of
from app.modules.reviews.models import Review
from app.modules.settings.service import load_settings
from app.modules.tours.models import Tour, TourDate
from app.modules.users.models import ProviderProfile, User, UserRole, UserStatus

__all__ = [
    "AdminPayoutFanout",
    "AdminProblemFanout",
    "AnnouncementFanout",
    "UserDirectory",
    "purge",
    "scan_reminders",
]

ANNOUNCEMENT_PAGE = 500
REMINDER_LIMIT = 500  # per scan and tick
REMINDER_BATCH = 100  # per transaction
APPROACHING_WITHIN = timedelta(hours=24)
REVIEW_REMINDER_AFTER = timedelta(days=3)
# A processed event is deleted after 30 days (retention), and with it the dedupe key that says
# "already asked". Bookings completed longer ago are left alone, so nobody is asked twice. It
# also keeps the first run from writing to everyone who ever booked. A booking asked about 3
# days after it completed keeps its key until day 33, so 31 days is safe.
REVIEW_REMINDER_UNTIL = timedelta(days=31)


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
        return RecipientContact(user_id=str(user.id), email=user.email or None, name=user.name)

    async def limits_emails_of(self, session: AsyncSession, actor_id: uuid.UUID) -> bool:
        """Only travelers: what a provider does with bookings needs a traveler's request first."""
        user = await session.get(User, actor_id)
        return user is not None and user.role is UserRole.traveler


# --- announcements ---------------------------------------------------------------

_AUDIENCE_ROLE = {"travelers": UserRole.traveler, "providers": UserRole.provider}


class AnnouncementFanout:
    """The subscriber of AnnouncementPublished: one notification for everyone in the audience.

    It runs in the relay's transaction, so an error undoes the whole announcement and the
    relay starts it again. The key per person keeps even a second run from doubling it."""

    def __init__(self, service_factory: ServiceFactory) -> None:
        self._service = service_factory

    async def __call__(self, session: AsyncSession, envelope: Envelope) -> None:
        data = parse_data(envelope)
        assert isinstance(data, AnnouncementPublishedData)  # what it is subscribed to
        service = self._service(session)
        after: uuid.UUID | None = None
        while people := await self._page(session, data.audience, after):
            for user_id, name in people:
                await service.ingest(
                    NotificationRequest(
                        recipient_id=str(user_id),
                        type="announcement",
                        data={"title": data.title, "body": data.body},
                        channel=Channel.in_app,
                        recipient=RecipientContact(user_id=str(user_id), email=None, name=name),
                        idempotency_key=f"evt:{envelope.id}:announcement:{user_id}",
                        source_event_id=envelope.id,
                    )
                )
            after = people[-1][0]

    async def _page(
        self, session: AsyncSession, audience: str, after: uuid.UUID | None
    ) -> list[tuple[uuid.UUID, str]]:
        stmt = select(User.id, User.name).where(User.status == UserStatus.active)
        if audience in _AUDIENCE_ROLE:
            stmt = stmt.where(User.role == _AUDIENCE_ROLE[audience])
        if after is not None:
            stmt = stmt.where(User.id > after)
        rows = await session.execute(stmt.order_by(User.id).limit(ANNOUNCEMENT_PAGE))
        return [(user_id, name) for user_id, name in rows]


class AdminProblemFanout:
    """The subscriber of BookingProblemReported for admins: one in-app notification each, like
    an announcement. The provider is told by the ordinary rules."""

    def __init__(self, service_factory: ServiceFactory) -> None:
        self._service = service_factory

    async def __call__(self, session: AsyncSession, envelope: Envelope) -> None:
        data = parse_data(envelope)
        assert isinstance(data, BookingProblemReportedData)  # what it is subscribed to
        summary = data.booking.model_dump(mode="json")
        await _tell_admins(
            session,
            self._service(session),
            envelope,
            "booking_problem_reported_admin",
            {**summary, "traveler_name": data.traveler.name},
        )


class AdminPayoutFanout:
    """The same for PayoutProblemReported: a provider says that a payout is wrong."""

    def __init__(self, service_factory: ServiceFactory) -> None:
        self._service = service_factory

    async def __call__(self, session: AsyncSession, envelope: Envelope) -> None:
        data = parse_data(envelope)
        assert isinstance(data, PayoutProblemReportedData)  # what it is subscribed to
        await _tell_admins(
            session,
            self._service(session),
            envelope,
            "payout_problem_admin",
            data.model_dump(mode="json", exclude={"provider"}),
        )


async def _tell_admins(
    session: AsyncSession,
    service: NotificationService,
    envelope: Envelope,
    template: str,
    data: dict[str, Any],
) -> None:
    stmt = (
        select(User.id, User.name)
        .where(User.status == UserStatus.active, User.role == UserRole.admin)
        .order_by(User.id)
    )
    for user_id, name in await session.execute(stmt):
        await service.ingest(
            NotificationRequest(
                recipient_id=str(user_id),
                type=template,
                data=data,
                channel=Channel.in_app,
                recipient=RecipientContact(user_id=str(user_id), email=None, name=name),
                idempotency_key=f"evt:{envelope.id}:problem:{user_id}",
                source_event_id=envelope.id,
            )
        )


# --- reminders -------------------------------------------------------------------

_Traveler, _Provider = aliased(User), aliased(User)
_Build = Callable[[Booking, Tour, TourDate, User, User], BaseModel]


def _approaching(
    booking: Booking, tour: Tour, date: TourDate, traveler: User, provider: User
) -> BaseModel:
    return TourDateApproachingData(
        booking=summary_of(booking, tour, date),
        starts_on=date.date,
        starts_at=date.starts_at,
        traveler=recipient_of(traveler),
        provider=recipient_of(provider),
    )


def _completion_due(after_days: int) -> _Build:
    def build(
        booking: Booking, tour: Tour, date: TourDate, traveler: User, provider: User
    ) -> BaseModel:
        return BookingCompletionDueData(
            booking=summary_of(booking, tour, date),
            auto_complete_at=auto_complete_at(date.ends_at, after_days),
            provider=recipient_of(provider),
        )

    return build


def _review_due(
    booking: Booking, tour: Tour, date: TourDate, traveler: User, provider: User
) -> BaseModel:
    return ReviewReminderDueData(
        booking=summary_of(booking, tour, date), traveler=recipient_of(traveler)
    )


async def scan_reminders(sessions: Sessions, now: datetime, limit: int = REMINDER_LIMIT) -> int:
    """Publish the reminders that are due and return how many. Running it again, or twice at
    once, reminds nobody twice: each booking's event has a dedupe key."""
    # Within a day of the start. With a tick every 30 minutes it arrives 23 to 24 hours ahead.
    approaching = await _scan(
        sessions,
        "TourDateApproaching",
        _approaching,
        limit,
        Booking.status == BookingStatus.accepted,
        TourDate.starts_at > now,
        TourDate.starts_at <= now + APPROACHING_WITHIN,
    )
    async with sessions() as session:
        after_days = (await load_settings(session)).auto_complete_after_days
    # Once the tour has ended: the provider learns it completes by itself unless they act.
    completion = await _scan(
        sessions,
        "BookingCompletionDue",
        _completion_due(after_days),
        limit,
        Booking.status == BookingStatus.accepted,
        Booking.completion_held_at.is_(None),
        TourDate.ends_at <= now,
        # Not for trips long over, such as on the first run.
        TourDate.ends_at > now - timedelta(days=after_days),
    )
    reviews = await _scan(
        sessions,
        "ReviewReminderDue",
        _review_due,
        limit,
        Booking.status == BookingStatus.completed,
        Booking.completed_at <= now - REVIEW_REMINDER_AFTER,
        Booking.completed_at > now - REVIEW_REMINDER_UNTIL,
        _Traveler.status == UserStatus.active,  # the others cannot sign in to write one
        # One review of a tour is all that a traveler can write.
        ~select(Review.id)
        .where(Review.tour_id == Booking.tour_id, Review.traveler_id == Booking.traveler_id)
        .exists(),
    )
    return approaching + completion + reviews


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
