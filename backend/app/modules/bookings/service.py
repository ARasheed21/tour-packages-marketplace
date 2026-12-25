import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.clock import utc_now
from app.core.db import violated_constraint
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.pagination import PageParams, id_from_cursor, split_page
from app.modules.audit.service import record
from app.modules.bookings.events import publish_booking_change, publish_problem_reported
from app.modules.bookings.models import (
    IDEMPOTENCY_CONSTRAINT,
    Booking,
    BookingStatus,
    CancelledBy,
    CompletedBy,
)
from app.modules.bookings.repository import BookingFilters, BookingRepository
from app.modules.bookings.schemas import (
    AdminBookingCancel,
    AdminBookingComplete,
    AdminBookingNoShow,
    AdminBookingUpdate,
    AdminHoldRelease,
    BookingCreate,
)
from app.modules.bookings.states import REPORT_DAYS, BookingAction, auto_complete_at
from app.modules.bookings.workflow import apply_action
from app.modules.cancellation.service import policy_terms
from app.modules.settings.service import load_settings
from app.modules.tours.models import Tour, TourDate, TourDateStatus
from app.modules.tours.pricing import price_of
from app.modules.tours.repository import TourRepository
from app.modules.tours.service import provider_id_of
from app.modules.users.models import User, UserStatus
from app.modules.users.policies import require_approved

# What the traveler saw of the tour. Only compared, never saved from the request.
_SEEN = {"cancellation_policy_id", "price_per_person"}


def _check_bookable(tour: Tour, date: TourDate, travelers: int) -> None:
    if date.status is not TourDateStatus.open or date.starts_at <= utc_now():
        raise ConflictError("TOUR_DATE_UNAVAILABLE", "This tour date can no longer be booked.")
    assert tour.max_group_size is not None  # a published tour is complete
    if travelers > tour.max_group_size:
        raise UnprocessableError(
            "GROUP_TOO_LARGE",
            "The group is larger than this tour allows.",
            {"requested": travelers, "max_group_size": tour.max_group_size},
        )
    if travelers > date.available_capacity:
        raise ConflictError(
            "INSUFFICIENT_CAPACITY",
            "The selected tour date does not have enough capacity.",
            {"requested": travelers, "available": date.available_capacity},
        )


def _window_closed() -> ConflictError:
    return ConflictError(
        "PROBLEM_WINDOW_CLOSED",
        "It's too late to report a problem with this booking. Contact our support instead.",
    )


class BookingService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = BookingRepository(session)

    async def create(
        self,
        user: User,
        data: BookingCreate,
        request: Request | None,
        idempotency_key: str | None = None,
        *,
        payments_on: bool = False,
    ) -> Booking:
        """Check and reserve under the date's row lock, so a date can never be oversold.

        payments_on: whether the platform takes payments now. Then the traveler pays this booking
        online, if its provider takes part and it costs anything. That never changes later.

        Repeating a request with the same key returns the booking it made the first time."""
        traveler_id = user.id
        if found := await self._replay(traveler_id, idempotency_key, data):
            return found
        # A suspension of this traveler either finished first and is seen here, or waits for
        # this request and then closes it.
        if await self.repo.lock_traveler_status(traveler_id) is UserStatus.suspended:
            raise ForbiddenError("ACCOUNT_SUSPENDED", "This account is suspended.")
        tour = await self.repo.lock_public_tour(data.tour_id)
        date = await self.repo.lock_date(data.tour_date_id, tour.id) if tour else None
        # Look again now that we hold the locks: a simultaneous request with this key may have
        # got here first, whatever happened to the tour since.
        if found := await self._replay(traveler_id, idempotency_key, data):
            await self.session.commit()  # nothing to save, but this releases the locks
            return found
        if tour is None:
            raise NotFoundError("Tour not found.")
        if date is None:
            raise NotFoundError("Tour date not found.")
        _check_bookable(tour, date, data.number_of_travelers)
        # The tour's lock keeps its policy as it is until this booking is saved.
        assert tour.cancellation_policy_id is not None  # a published tour is complete
        terms = await policy_terms(self.session, tour.cancellation_policy_id)
        if data.cancellation_policy_id not in (None, terms.policy_id):
            raise ConflictError(
                "CANCELLATION_POLICY_CHANGED",
                "This tour has another cancellation policy now. Read it before you book.",
                {"cancellation_terms": terms.model_dump(mode="json")},
            )
        price = price_of(tour, date)  # the same locks keep the price
        if data.price_per_person not in (None, price):
            raise ConflictError(
                "PRICE_CHANGED",
                "This date has another price now. Look at it before you book.",
                {"price_per_person": str(price), "currency": tour.currency},
            )
        settings = await load_settings(self.session)
        await self._check_open_requests(
            traveler_id, date.id, settings.max_open_requests_per_traveler
        )
        seats_before = date.available_capacity
        date.reserved_capacity += data.number_of_travelers
        total = price * data.number_of_travelers
        pay_online = (
            payments_on and total > 0 and await self.repo.provider_takes_payments(tour.provider_id)
        )
        booking = Booking(
            **data.model_dump(exclude=_SEEN),
            traveler_id=traveler_id,
            idempotency_key=idempotency_key,
            unit_price=price,
            total_price=total,
            cancellation_terms=terms.model_dump(mode="json"),
            payment_required=pay_online,
            commission_percent=settings.commission_percent if pay_online else None,
        )
        self.session.add(booking)
        try:
            await self.session.flush()
        except IntegrityError as exc:  # the key was used for another date at the same moment
            await self.session.rollback()
            if violated_constraint(exc) == IDEMPOTENCY_CONSTRAINT:
                found = await self._replay(traveler_id, idempotency_key, data)
                if found is not None:
                    return found
            raise
        await record(
            self.session,
            AuditEntry(
                actor_id=traveler_id,
                action="booking.created",
                entity_type="booking",
                entity_id=booking.id,
                changes={"status": [None, BookingStatus.pending.value]},
                metadata={"travelers": data.number_of_travelers},
            ),
        )
        await publish_booking_change(
            self.session,
            booking,
            BookingStatus.pending,
            actor_id=traveler_id,
            seats_before=seats_before,
        )
        await self.session.commit()
        return await self._get(booking.id)

    async def _check_open_requests(
        self, traveler_id: uuid.UUID, date_id: uuid.UUID, limit: int
    ) -> None:
        """Requests hold places, so nobody may pile them up: not in all, and not on one date,
        where they could hold more than the largest group. Needs the traveler's lock."""
        waiting = await self.repo.uncertain_of_traveler(traveler_id)
        for booking_id, its_date in waiting:
            if its_date == date_id:
                raise ConflictError(
                    "DATE_ALREADY_REQUESTED",
                    "You already have a request for this date that waits for an answer or a "
                    "payment. Cancel it first if you want to change it.",
                    {"booking_id": str(booking_id)},
                )
        if len(waiting) >= limit:
            raise ConflictError(
                "TOO_MANY_OPEN_REQUESTS",
                "You have too many requests waiting for an answer or a payment. "
                "Wait for an answer, pay or cancel one first.",
                {"limit": limit},
            )

    async def _replay(
        self, traveler_id: uuid.UUID, key: str | None, data: BookingCreate
    ) -> Booking | None:
        booking = await self.repo.get_by_key(traveler_id, key) if key else None
        if booking is None:
            return None
        # Compared with the booking's own copy: the tour may have another policy or price by now.
        sent = data.model_dump(exclude=_SEEN)
        other = data.cancellation_policy_id not in (
            None,
            booking.terms.policy_id,
        ) or data.price_per_person not in (None, booking.unit_price)
        if other or any(getattr(booking, k) != v for k, v in sent.items()):
            raise ConflictError(
                "IDEMPOTENCY_CONFLICT",
                "This Idempotency-Key was already used for a different booking request.",
            )
        return booking

    async def list_page(
        self, filters: BookingFilters, params: PageParams
    ) -> tuple[list[Booking], str | None]:
        rows = await self.repo.list_page(filters, params.limit, id_from_cursor(params.cursor))
        return split_page(rows, params.limit)

    async def get_for_traveler(self, user: User, booking_id: uuid.UUID) -> Booking:
        return await self._get(booking_id, traveler_id=user.id)

    async def report_problem(
        self, user: User, booking_id: uuid.UUID, note: str, request: Request | None
    ) -> Booking:
        """Hold the booking for an admin: it doesn't complete by itself, the provider can't
        complete it, and its money isn't paid out. Reporting again while it is held changes
        nothing."""
        booking = await self.get_for_traveler(user, booking_id)
        _, date, booking = await self.repo.lock_for_change(booking)
        days = (await load_settings(self.session)).auto_complete_after_days
        now = utc_now()
        S = BookingStatus
        if booking.status is S.accepted:
            if now < date.starts_at:
                raise ConflictError(
                    "TOUR_NOT_STARTED", "You can report a problem once the tour has started."
                )
            open_until = auto_complete_at(date.ends_at, days)
        elif booking.status in (S.no_show, S.completed):
            assert booking.completed_at is not None  # the database checks it
            if booking.status is S.completed and booking.completed_by == CompletedBy.admin.value:
                raise _window_closed()  # our team has looked at it already
            open_until = booking.completed_at + timedelta(days=REPORT_DAYS)
        else:
            raise ConflictError(
                "INVALID_STATE_TRANSITION",
                f"A problem can't be reported for a booking that is {booking.status.value}.",
                {"from": booking.status.value, "action": "report_problem"},
            )
        if booking.completion_held_at is not None:
            await self.session.commit()  # already held: nothing to save
            return await self._get(booking.id)
        if now >= open_until:
            raise _window_closed()
        booking.completion_held_at = now
        booking.completion_hold_note = note
        await record(
            self.session,
            AuditEntry(
                actor_id=user.id,
                action="booking.completion_held",
                entity_type="booking",
                entity_id=booking.id,
                changes={"held": [False, True]},  # not the note: people type details there
                reason="problem_reported",
            ),
        )
        await publish_problem_reported(self.session, booking, actor_id=user.id)
        await self.session.commit()
        return await self._get(booking.id)

    async def cancel_own(
        self,
        user: User,
        booking_id: uuid.UUID,
        reason: str | None,
        request: Request | None,
        confirmed_penalty: Decimal = Decimal(0),
    ) -> Booking:
        """confirmed_penalty is the amount the traveler was shown. If another one is due by
        now, nothing happens and they see that one first."""
        booking = await self.get_for_traveler(user, booking_id)
        return await self._act(
            booking,
            BookingAction.cancel,
            user,
            request,
            reason=reason,
            cancelled_by=CancelledBy.traveler,
            confirmed_penalty=confirmed_penalty,
        )

    # --- provider --------------------------------------------------------------------

    async def get_for_provider(self, user: User, booking_id: uuid.UUID) -> Booking:
        return await self._get(booking_id, provider_id=provider_id_of(user))

    async def _lock_for_answer(self, user: User, booking_id: uuid.UUID) -> Booking:
        """The provider's booking, with their approval held until commit. A suspension that
        started after the request arrived is seen here, or waits for this answer."""
        booking = await self.get_for_provider(user, booking_id)
        require_approved(await TourRepository(self.session).lock_provider_status(booking.tour_id))
        return booking

    async def accept(
        self, user: User, booking_id: uuid.UUID, note: str | None, request: Request | None
    ) -> Booking:
        booking = await self._lock_for_answer(user, booking_id)
        return await self._answer(booking, BookingAction.accept, user, note, request)

    async def reject(
        self, user: User, booking_id: uuid.UUID, note: str, request: Request | None
    ) -> Booking:
        booking = await self._lock_for_answer(user, booking_id)
        return await self._answer(booking, BookingAction.reject, user, note, request)

    async def _answer(
        self,
        booking: Booking,
        action: BookingAction,
        user: User,
        note: str | None,
        request: Request | None,
    ) -> Booking:
        return await self._act(booking, action, user, request, note=note)

    async def complete(self, user: User, booking_id: uuid.UUID, request: Request | None) -> Booking:
        booking = await self._lock_for_answer(user, booking_id)
        return await self._act(
            booking, BookingAction.complete, user, request, by=CompletedBy.provider
        )

    async def no_show(self, user: User, booking_id: uuid.UUID, request: Request | None) -> Booking:
        booking = await self._lock_for_answer(user, booking_id)
        return await self._act(
            booking, BookingAction.no_show, user, request, by=CompletedBy.provider
        )

    async def cancel_as_provider(
        self, user: User, booking_id: uuid.UUID, reason: str, request: Request | None
    ) -> Booking:
        """The provider can't run the trip after all. It costs the traveler nothing."""
        booking = await self._lock_for_answer(user, booking_id)
        return await self._act(
            booking,
            BookingAction.provider_cancel,
            user,
            request,
            reason=reason,
            cancelled_by=CancelledBy.provider,
        )

    # --- admin -----------------------------------------------------------------------

    async def get_for_admin(self, booking_id: uuid.UUID) -> Booking:
        return await self._get(booking_id)

    async def update_as_admin(
        self,
        admin: User,
        booking_id: uuid.UUID,
        data: AdminBookingUpdate,
        request: Request | None,
    ) -> Booking:
        """Every admin decision also ends a traveler's problem report: it has been looked at."""
        booking = await self._get(booking_id)
        S = BookingStatus
        if isinstance(data, AdminHoldRelease):
            return await self._release_hold(admin, booking)
        if isinstance(data, AdminBookingCancel):
            return await self._act(
                booking,
                BookingAction.cancel,
                admin,
                request,
                reason=data.reason,
                cancelled_by=CancelledBy.admin,
                release_hold=True,
            )
        if isinstance(data, AdminBookingComplete):
            action = (
                BookingAction.correct_to_completed
                if booking.status is S.no_show
                else BookingAction.complete
            )
        else:
            assert isinstance(data, AdminBookingNoShow)
            action = (
                BookingAction.correct_to_no_show
                if booking.status is S.completed
                else BookingAction.no_show
            )
        return await self._act(
            booking, action, admin, request, by=CompletedBy.admin, release_hold=True
        )

    async def _release_hold(self, admin: User, booking: Booking) -> Booking:
        _, _, booking = await self.repo.lock_for_change(booking)
        if booking.completion_held_at is None:
            raise ConflictError(
                "INVALID_STATE_TRANSITION",
                "Nobody has reported a problem with this booking.",
                {"from": booking.status.value, "action": "release_hold"},
            )
        booking.completion_held_at = None
        booking.completion_hold_note = None
        await record(
            self.session,
            AuditEntry(
                actor_id=admin.id,
                action="booking.hold_released",
                entity_type="booking",
                entity_id=booking.id,
                changes={"held": [True, False]},
            ),
        )
        await self.session.commit()
        return await self._get(booking.id)

    # --- helpers ---------------------------------------------------------------------

    async def _act(
        self,
        booking: Booking,
        action: BookingAction,
        user: User,
        request: Request | None,
        **options: Any,
    ) -> Booking:
        await apply_action(
            self.session, booking, action, actor_id=user.id, request=request, **options
        )
        await self.session.commit()
        return await self._get(booking.id)

    async def _get(
        self,
        booking_id: uuid.UUID,
        *,
        traveler_id: uuid.UUID | None = None,
        provider_id: uuid.UUID | None = None,
    ) -> Booking:
        booking = await self.repo.get(booking_id, traveler_id=traveler_id, provider_id=provider_id)
        if booking is None:
            raise NotFoundError("Booking not found.")
        return booking
