import uuid
from dataclasses import dataclass

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.db import count_rows
from app.modules.reviews.models import Review, ReviewStatus
from app.modules.tours.models import Tour

_WITH_RELATIONS = (selectinload(Review.tour), selectinload(Review.traveler))


@dataclass(frozen=True)
class ReviewFilters:
    status: ReviewStatus | None = None
    tour_id: uuid.UUID | None = None
    rating: int | None = None


def _filtered(filters: ReviewFilters) -> Select[Review]:
    stmt = select(Review)
    if filters.status is not None:
        stmt = stmt.where(Review.status == filters.status)
    if filters.tour_id is not None:
        stmt = stmt.where(Review.tour_id == filters.tour_id)
    if filters.rating is not None:
        stmt = stmt.where(Review.rating == filters.rating)
    return stmt


class ReviewRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, review_id: uuid.UUID) -> Review | None:
        stmt = (
            select(Review)
            .where(Review.id == review_id)
            .options(*_WITH_RELATIONS)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def exists_for_traveler(self, tour_id: uuid.UUID, traveler_id: uuid.UUID) -> bool:
        stmt = select(Review.id).where(Review.tour_id == tour_id, Review.traveler_id == traveler_id)
        return (await self.session.execute(stmt.limit(1))).first() is not None

    async def list_page(
        self, filters: ReviewFilters, limit: int, before_id: uuid.UUID | None
    ) -> list[Review]:
        """Newest first, keyset on id. Fetches limit + 1."""
        stmt = _filtered(filters).options(*_WITH_RELATIONS).order_by(Review.id.desc())
        if before_id is not None:
            stmt = stmt.where(Review.id < before_id)
        return list((await self.session.execute(stmt.limit(limit + 1))).scalars())

    async def count(self, filters: ReviewFilters) -> int:
        return await count_rows(self.session, _filtered(filters))

    async def lock_tour(self, tour_id: uuid.UUID) -> Tour:
        """Whoever changes a tour's reviews must hold this lock."""
        stmt = (
            select(Tour)
            .where(Tour.id == tour_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one()

    async def recompute_rating(self, tour: Tour) -> None:
        """Set the locked tour's rating from its visible reviews."""
        await self.session.flush()
        stmt = select(func.count(), func.coalesce(func.round(func.avg(Review.rating), 2), 0)).where(
            Review.tour_id == tour.id, Review.status == ReviewStatus.visible
        )
        tour.review_count, tour.average_rating = (await self.session.execute(stmt)).one()
