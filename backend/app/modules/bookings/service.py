import uuid
from typing import Any

from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_today
from app.core.db import violated_constraint
from app.core.email import Email
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.pagination import PageParams, id_from_cursor, split_page
from app.modules.audit.service import record_audit
from app.modules.bookings.emails import (
    answer_email,
    cancelled_email_to_provider,
    cancelled_email_to_traveler,
    request_email,
)
from app.modules.bookings.models import IDEMPOTENCY_CONSTRAINT, Booking, BookingStatus
from app.modules.bookings.repository import BookingFilters, BookingRepository
from app.modules.bookings.schemas import AdminBookingCancel, AdminBookingComplete, BookingCreate
from app.modules.bookings.states import BookingAction
from app.modules.bookings.workflow import apply_action
from app.modules.settings.service import load_settings
from app.modules.tours.models import Tour, TourDate, TourDateStatus
from app.modules.tours.repository import TourRepository
from app.modules.tours.service import provider_id_of
from app.modules.users.models import User, UserStatus
from app.modules.users.policies import require_approved


def _check_bookable(tour: Tour, date: TourDate, travelers: int) -> None:
    if date.status is not TourDateStatus.open or date.date < utc_today():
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


class BookingService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = BookingRepository(session)
        # About changes that are saved. The caller sends them after its response.
        self.emails: list[Email] = []

    async def create(
        self,
        user: User,
        data: BookingCreate,
        request: Request | None,
        idempotency_key: str | None = None,
    ) -> Booking:
        """Check and reserve under the date's row lock, so a date can never be oversold.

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
        await self._check_open_requests(traveler_id)
        assert tour.price_per_person is not None
        date.reserved_capacity += data.number_of_travelers
        booking = Booking(
            **data.model_dump(),
            traveler_id=traveler_id,
            idempotency_key=idempotency_key,
            unit_price=tour.price_per_person,
            total_price=tour.price_per_person * data.number_of_travelers,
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
        await record_audit(
            self.session,
            actor_id=traveler_id,
            action="booking.created",
            entity_type="booking",
            entity_id=booking.id,
            metadata={"to": BookingStatus.pending.value, "travelers": data.number_of_travelers},
            request=request,
        )
        await self.session.commit()
        booking = await self._get(booking.id)
        self.emails.append(await request_email(self.session, booking))
        return booking

    async def _check_open_requests(self, traveler_id: uuid.UUID) -> None:
        """Requests hold places, so nobody may pile them up. Needs the traveler's lock."""
        limit = (await load_settings(self.session)).max_open_requests_per_traveler
        if len(await self.repo.pending_of_traveler(traveler_id)) >= limit:
            raise ConflictError(
                "TOO_MANY_OPEN_REQUESTS",
                "You have too many requests waiting for an answer. "
                "Wait for an answer or cancel one first.",
                {"limit": limit},
            )

    async def _replay(
        self, traveler_id: uuid.UUID, key: str | None, data: BookingCreate
    ) -> Booking | None:
        booking = await self.repo.get_by_key(traveler_id, key) if key else None
        if booking and any(getattr(booking, k) != v for k, v in data.model_dump().items()):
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

    async def cancel_own(
        self, user: User, booking_id: uuid.UUID, reason: str | None, request: Request | None
    ) -> Booking:
        booking = await self.get_for_traveler(user, booking_id)
        return await self._act(
            booking,
            BookingAction.cancel,
            user,
            request,
            reason=reason,
            cutoff_hours=(await load_settings(self.session)).cancellation_cutoff_hours,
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
        booking = await self._act(booking, action, user, request, note=note)
        self.emails.append(answer_email(booking))
        return booking

    async def complete(self, user: User, booking_id: uuid.UUID, request: Request | None) -> Booking:
        booking = await self._lock_for_answer(user, booking_id)
        return await self._act(booking, BookingAction.complete, user, request)

    # --- admin -----------------------------------------------------------------------

    async def get_for_admin(self, booking_id: uuid.UUID) -> Booking:
        return await self._get(booking_id)

    async def update_as_admin(
        self,
        admin: User,
        booking_id: uuid.UUID,
        data: AdminBookingCancel | AdminBookingComplete,
        request: Request | None,
    ) -> Booking:
        booking = await self._get(booking_id)
        if isinstance(data, AdminBookingCancel):
            booking = await self._act(
                booking, BookingAction.cancel, admin, request, reason=data.reason
            )
            self.emails.append(cancelled_email_to_traveler(booking))
            self.emails.append(await cancelled_email_to_provider(self.session, booking))
            return booking
        return await self._act(booking, BookingAction.complete, admin, request)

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
