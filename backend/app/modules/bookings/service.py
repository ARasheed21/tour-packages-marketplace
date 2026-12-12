import uuid

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_today
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.core.pagination import PageParams, id_from_cursor, split_page
from app.modules.audit.service import record_audit
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.repository import BookingFilters, BookingRepository
from app.modules.bookings.schemas import BookingCreate
from app.modules.tours.models import Tour, TourDate, TourDateStatus
from app.modules.users.models import User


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

    async def create(self, user: User, data: BookingCreate, request: Request | None) -> Booking:
        """Check and reserve under the date's row lock, so a date can never be oversold."""
        tour = await self.repo.lock_public_tour(data.tour_id)
        if tour is None:
            raise NotFoundError("Tour not found.")
        date = await self.repo.lock_date(data.tour_date_id, tour.id)
        if date is None:
            raise NotFoundError("Tour date not found.")
        _check_bookable(tour, date, data.number_of_travelers)
        assert tour.price_per_person is not None
        date.reserved_capacity += data.number_of_travelers
        booking = Booking(
            **data.model_dump(),
            traveler_id=user.id,
            unit_price=tour.price_per_person,
            total_price=tour.price_per_person * data.number_of_travelers,
        )
        self.session.add(booking)
        await self.session.flush()
        await record_audit(
            self.session,
            actor_id=user.id,
            action="booking.created",
            entity_type="booking",
            entity_id=booking.id,
            metadata={"to": BookingStatus.pending.value, "travelers": data.number_of_travelers},
            request=request,
        )
        await self.session.commit()
        return await self._get(booking.id)

    async def list_page(
        self, filters: BookingFilters, params: PageParams
    ) -> tuple[list[Booking], str | None]:
        rows = await self.repo.list_page(filters, params.limit, id_from_cursor(params.cursor))
        return split_page(rows, params.limit)

    async def get_for_traveler(self, user: User, booking_id: uuid.UUID) -> Booking:
        return await self._get(booking_id, traveler_id=user.id)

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
