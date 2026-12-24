import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import Select, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import ORMOption

from app.core.db import count_rows
from app.modules.bookings.models import Booking, BookingStatus, CancelledBy, ExpiredReason
from app.modules.bookings.states import OPEN_STATUSES, UNCERTAIN_STATUSES
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import ApprovalStatus, ProviderProfile, User, UserStatus

_WITH_RELATIONS: tuple[ORMOption, ...] = (
    selectinload(Booking.tour).selectinload(Tour.provider),
    selectinload(Booking.tour_date),
    selectinload(Booking.traveler),
    selectinload(Booking.review),
)


@dataclass(frozen=True)
class BookingFilters:
    status: BookingStatus | None = None
    traveler_id: uuid.UUID | None = None
    provider_id: uuid.UUID | None = None
    tour_id: uuid.UUID | None = None
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    cancelled_by: CancelledBy | None = None
    held: bool | None = None  # a traveler reported a problem that an admin hasn't resolved


def _filtered(filters: BookingFilters) -> Select[Booking]:
    stmt = select(Booking)
    if filters.status is not None:
        stmt = stmt.where(Booking.status == filters.status)
    if filters.traveler_id is not None:
        stmt = stmt.where(Booking.traveler_id == filters.traveler_id)
    if filters.tour_id is not None:
        stmt = stmt.where(Booking.tour_id == filters.tour_id)
    if filters.cancelled_by is not None:
        stmt = stmt.where(Booking.cancelled_by == filters.cancelled_by.value)
    if filters.held is not None:
        held = Booking.completion_held_at.is_not(None)
        stmt = stmt.where(held if filters.held else ~held)
    if filters.provider_id is not None:
        stmt = stmt.join(Tour, Tour.id == Booking.tour_id).where(
            Tour.provider_id == filters.provider_id
        )
    if filters.date_from is not None or filters.date_to is not None:
        stmt = stmt.join(TourDate, TourDate.id == Booking.tour_date_id)
        if filters.date_from is not None:
            stmt = stmt.where(TourDate.date >= filters.date_from)
        if filters.date_to is not None:
            stmt = stmt.where(TourDate.date <= filters.date_to)
    return stmt


class BookingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def lock_traveler_status(self, traveler_id: uuid.UUID) -> UserStatus:
        """Until this transaction ends, nobody can suspend the account and it cannot make another
        booking. Take it before any tour."""
        stmt = select(User.status).where(User.id == traveler_id).with_for_update(key_share=True)
        return (await self.session.execute(stmt)).scalar_one()

    async def provider_takes_payments(self, provider_id: uuid.UUID) -> bool:
        stmt = select(ProviderProfile.online_payments).where(ProviderProfile.id == provider_id)
        return (await self.session.execute(stmt)).scalar_one()

    async def set_phone(self, booking_id: uuid.UUID, phone: str) -> None:
        """The caller has checked that the booking has none that can be called."""
        await self.session.execute(
            update(Booking).where(Booking.id == booking_id).values(contact_phone=phone)
        )

    async def get(
        self,
        booking_id: uuid.UUID,
        *,
        traveler_id: uuid.UUID | None = None,
        provider_id: uuid.UUID | None = None,
    ) -> Booking | None:
        """Load a booking with its relations, always from the database.

        With an owner id, someone else's booking is reported as missing."""
        stmt = (
            select(Booking)
            .where(Booking.id == booking_id)
            .options(*_WITH_RELATIONS)
            .execution_options(populate_existing=True)
        )
        if traveler_id is not None:
            stmt = stmt.where(Booking.traveler_id == traveler_id)
        if provider_id is not None:
            stmt = stmt.join(Tour, Tour.id == Booking.tour_id).where(
                Tour.provider_id == provider_id
            )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_key(self, traveler_id: uuid.UUID, key: str) -> Booking | None:
        stmt = (
            select(Booking)
            .where(Booking.traveler_id == traveler_id, Booking.idempotency_key == key)
            .options(*_WITH_RELATIONS)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_page(
        self, filters: BookingFilters, limit: int, before_id: uuid.UUID | None
    ) -> list[Booking]:
        """Newest first, keyset on id. Fetches limit + 1."""
        stmt = (
            _filtered(filters)
            .options(*_WITH_RELATIONS)
            .order_by(Booking.id.desc())
            .execution_options(populate_existing=True)
        )
        if before_id is not None:
            stmt = stmt.where(Booking.id < before_id)
        return list((await self.session.execute(stmt.limit(limit + 1))).scalars())

    async def count(self, filters: BookingFilters) -> int:
        return await count_rows(self.session, _filtered(filters))

    async def uncertain_of_traveler(
        self, traveler_id: uuid.UUID
    ) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """Their requests that wait for an answer or for a payment, each with its date."""
        stmt = (
            select(Booking.id, Booking.tour_date_id)
            .where(Booking.traveler_id == traveler_id, Booking.status.in_(UNCERTAIN_STATUSES))
            .order_by(Booking.id)
        )
        return [(row[0], row[1]) for row in await self.session.execute(stmt)]

    async def pending_due(
        self, now: dt.datetime, sent_before: dt.datetime, limit: int
    ) -> list[tuple[uuid.UUID, ExpiredReason]]:
        """Requests that wait for an answer although their tour has started (date_passed) or
        they were sent before `sent_before` (no_answer), oldest first. A started tour wins."""
        started = TourDate.starts_at <= now
        stmt = (
            select(Booking.id, started)
            .join(TourDate, TourDate.id == Booking.tour_date_id)
            .where(
                Booking.status == BookingStatus.pending,
                or_(Booking.created_at < sent_before, started),
            )
            .order_by(Booking.created_at, Booking.id)
            .limit(limit)
        )
        return [
            (booking_id, ExpiredReason.date_passed if passed else ExpiredReason.no_answer)
            for booking_id, passed in (await self.session.execute(stmt)).all()
        ]

    async def payment_due(
        self, due_before: dt.datetime, limit: int
    ) -> list[tuple[uuid.UUID, dt.datetime]]:
        """Bookings that should have been paid by then, with their deadline, oldest first."""
        stmt = (
            select(Booking.id, Booking.payment_due_at)
            .where(
                Booking.status == BookingStatus.awaiting_payment,
                Booking.payment_due_at <= due_before,
            )
            .order_by(Booking.payment_due_at, Booking.id)
            .limit(limit)
        )
        rows = (await self.session.execute(stmt)).all()
        return [(booking_id, due_at) for booking_id, due_at in rows if due_at is not None]

    async def completion_due(
        self, now: dt.datetime, after_days: int, limit: int
    ) -> list[uuid.UUID]:
        """Accepted bookings nobody objected to, whose tour ended `after_days` ago or more,
        oldest tour first."""
        stmt = (
            select(Booking.id)
            .join(TourDate, TourDate.id == Booking.tour_date_id)
            .where(
                Booking.status == BookingStatus.accepted,
                Booking.completion_held_at.is_(None),
                TourDate.ends_at <= now - dt.timedelta(days=after_days),
            )
            .order_by(TourDate.ends_at, Booking.id)
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars())

    async def start_moved(self, date_id: uuid.UUID, starts_at: dt.datetime) -> None:
        """The date's start moved: its open bookings may be cancelled for free from now on, and
        nobody has longer to pay than until the new start.
        The caller holds the date's lock, so none of them can change meanwhile."""
        await self.session.execute(
            update(Booking)
            .where(
                Booking.tour_date_id == date_id,
                Booking.status.in_(OPEN_STATUSES),
            )
            .values(
                free_cancellation=True,
                # Stays empty when there is no deadline: LEAST would give the start instead.
                payment_due_at=case(
                    (
                        Booking.payment_due_at.is_not(None),
                        func.least(Booking.payment_due_at, starts_at),
                    ),
                ),
            )
        )

    # --- locks: always provider, then tour, then date, then booking ------------------

    async def lock_public_tour(self, tour_id: uuid.UUID) -> Tour | None:
        """Keep a tour bookable until commit, or None if the public cannot see it.

        A shared lock: travelers do not wait for each other here, but unpublishing the
        tour or suspending its provider waits for them."""
        stmt = (
            select(Tour)
            .join(ProviderProfile, ProviderProfile.id == Tour.provider_id)
            .where(
                Tour.id == tour_id,
                Tour.status == TourStatus.published,
                ProviderProfile.approval_status == ApprovalStatus.approved,
            )
            .with_for_update(of=Tour, read=True)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def lock_date(self, date_id: uuid.UUID, tour_id: uuid.UUID) -> TourDate | None:
        """Whoever changes reserved_capacity must hold this lock."""
        stmt = (
            select(TourDate)
            .where(TourDate.id == date_id, TourDate.tour_id == tour_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def lock_for_change(self, booking: Booking) -> tuple[Tour, TourDate, Booking]:
        """Lock everything a status change can touch, and read it fresh."""
        tour = (
            await self.session.execute(
                select(Tour)
                .where(Tour.id == booking.tour_id)
                .with_for_update(key_share=True)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        date = await self.lock_date(booking.tour_date_id, booking.tour_id)
        assert date is not None
        fresh = (
            await self.session.execute(
                select(Booking)
                .where(Booking.id == booking.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        return tour, date, fresh

    async def lock_uncertain_of_provider(self, provider_id: uuid.UUID) -> list[Booking]:
        """Lock every booking on a provider's tours that waits for an answer or a payment, after
        the tours and the dates they are on: all that `lock_for_change` takes for each of them."""
        waiting = (
            select(Booking.tour_id, Booking.tour_date_id)
            .join(Tour, Tour.id == Booking.tour_id)
            .where(Tour.provider_id == provider_id, Booking.status.in_(UNCERTAIN_STATUSES))
        ).subquery()
        await self.session.execute(
            select(Tour.id)
            .where(Tour.id.in_(select(waiting.c.tour_id)))
            .order_by(Tour.id)
            .with_for_update(key_share=True)
        )
        dates = await self.session.execute(
            select(TourDate.id)
            .where(TourDate.id.in_(select(waiting.c.tour_date_id)))
            .order_by(TourDate.id)
            .with_for_update()
        )
        bookings = await self.session.execute(
            select(Booking)
            .where(
                Booking.tour_date_id.in_(dates.scalars().all()),
                Booking.status.in_(UNCERTAIN_STATUSES),
            )
            .order_by(Booking.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return list(bookings.scalars())
