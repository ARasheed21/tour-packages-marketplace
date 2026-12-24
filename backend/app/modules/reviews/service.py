import uuid

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.errors import ConflictError, NotFoundError
from app.core.pagination import PageParams, id_from_cursor, split_page
from app.modules.audit.service import record
from app.modules.bookings.models import BookingStatus
from app.modules.bookings.repository import BookingRepository
from app.modules.reviews.events import publish_review_submitted
from app.modules.reviews.models import Review, ReviewStatus
from app.modules.reviews.repository import ReviewFilters, ReviewRepository
from app.modules.reviews.schemas import ReviewCreate
from app.modules.tours.browse import TourBrowser
from app.modules.users.models import User


class ReviewService:
    """Every change holds the tour's row lock, so its rating always matches its reviews."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ReviewRepository(session)

    async def create(self, user: User, booking_id: uuid.UUID, data: ReviewCreate) -> Review:
        booking = await BookingRepository(self.session).get(booking_id, traveler_id=user.id)
        if booking is None:
            raise NotFoundError("Booking not found.")
        if booking.status is not BookingStatus.completed:  # completed is final, so no lock needed
            raise ConflictError("REVIEW_NOT_ALLOWED", "Only completed bookings can be reviewed.")
        tour = await self.repo.lock_tour(booking.tour_id)
        # One voice each, however often they booked it. The tour's lock makes two at once wait.
        if await self.repo.exists_for_traveler(tour.id, user.id):
            raise ConflictError("REVIEW_ALREADY_EXISTS", "You have already reviewed this tour.")
        review = Review(
            booking_id=booking_id,
            tour_id=tour.id,
            traveler_id=user.id,
            confirmed=await self.repo.is_confirmed(user.id, booking_id),
            **data.model_dump(),
        )
        self.session.add(review)
        await self.repo.recompute_rating(tour)
        await publish_review_submitted(self.session, review, tour, actor_id=user.id)
        await self.session.commit()
        await self.session.refresh(review)
        return review

    async def list_public(
        self, tour_id: uuid.UUID, params: PageParams
    ) -> tuple[list[Review], str | None]:
        await TourBrowser(self.session).get(tour_id)  # 404 unless the public can see the tour
        filters = ReviewFilters(tour_id=tour_id, status=ReviewStatus.visible)
        return await self.list_page(filters, params)

    async def list_page(
        self, filters: ReviewFilters, params: PageParams
    ) -> tuple[list[Review], str | None]:
        rows = await self.repo.list_page(filters, params.limit, id_from_cursor(params.cursor))
        return split_page(rows, params.limit)

    async def moderate(
        self, review_id: uuid.UUID, target: ReviewStatus, admin: User, request: Request | None
    ) -> Review:
        tour = await self.repo.lock_tour((await self._get(review_id)).tour_id)
        review = await self._get(review_id)  # read again now that nobody else can change it
        previous = review.status
        if previous is target:
            raise ConflictError(
                "INVALID_STATE_TRANSITION",
                f"This review is already {target.value}.",
                {"from": previous.value, "to": target.value},
            )
        review.status = target
        await self.repo.recompute_rating(tour)
        await record(
            self.session,
            AuditEntry(
                actor_id=admin.id,
                action="review.hidden" if target is ReviewStatus.hidden else "review.restored",
                entity_type="review",
                entity_id=review.id,
                changes={"status": [previous.value, target.value]},
            ),
        )
        await self.session.commit()
        return await self._get(review_id)

    async def _get(self, review_id: uuid.UUID) -> Review:
        review = await self.repo.get(review_id)
        if review is None:
            raise NotFoundError("Review not found.")
        return review
