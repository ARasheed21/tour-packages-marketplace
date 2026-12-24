import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import Field, StringConstraints

from app.core.schemas import RequestModel, ResponseModel
from app.modules.reviews.models import Review, ReviewStatus

Rating = Annotated[int, Field(strict=True, ge=1, le=5)]
Comment = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]

Confirmed = Annotated[
    bool,
    Field(
        description="The traveler paid online or signs in with Google. Only these reviews make "
        "up the tour's rating."
    ),
]


class ReviewCreate(RequestModel):
    """One review per completed booking. It cannot be changed afterwards."""

    rating: Rating
    comment: Comment | None = None


class ReviewOut(ResponseModel):
    """A review as its author sees it."""

    id: uuid.UUID
    booking_id: uuid.UUID
    tour_id: uuid.UUID
    rating: int
    comment: str | None
    status: ReviewStatus
    created_at: datetime


def public_name(name: str) -> str:
    """First name and last initial: "Mona Adel Hassan" becomes "Mona H."."""
    first, *rest = name.split() or ["Traveler"]
    return f"{first} {rest[-1][0]}." if rest else first


class PublicReviewOut(ResponseModel):
    id: uuid.UUID
    rating: int
    comment: str | None
    reviewer_name: Annotated[str, Field(description="First name and last initial only.")]
    confirmed: Confirmed
    created_at: datetime

    @classmethod
    def build(cls, review: Review) -> Self:
        return cls(
            id=review.id,
            rating=review.rating,
            comment=review.comment,
            reviewer_name=public_name(review.traveler.name),
            confirmed=review.confirmed,
            created_at=review.created_at,
        )


class ReviewTourRef(ResponseModel):
    id: uuid.UUID
    title: str
    slug: str


class ReviewTravelerRef(ResponseModel):
    id: uuid.UUID
    name: str
    email: str


class AdminReviewOut(ReviewOut):
    tour: ReviewTourRef
    traveler: ReviewTravelerRef
    confirmed: Confirmed
    updated_at: datetime
