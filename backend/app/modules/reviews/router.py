import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.core.deps import AdminUser, SessionDep, TravelerUser
from app.core.error_catalog import documents
from app.core.pagination import AdminPage, AdminPageInfo, Page, PageInfo, PageParamsDep
from app.gateway import cache_public, idempotent
from app.modules.reviews.models import ReviewStatus
from app.modules.reviews.repository import ReviewFilters
from app.modules.reviews.schemas import AdminReviewOut, PublicReviewOut, ReviewCreate, ReviewOut
from app.modules.reviews.service import ReviewService

traveler_router = APIRouter(tags=["bookings"])
public_router = APIRouter(tags=["tours"])
admin_router = APIRouter(prefix="/admin/reviews", tags=["admin: reviews"])


@traveler_router.post(
    "/bookings/{booking_id}/reviews",
    responses=documents(
        "REVIEW_ALREADY_EXISTS",
        "REVIEW_NOT_ALLOWED",
        "IDEMPOTENCY_IN_PROGRESS",
        "IDEMPOTENCY_KEY_REUSED",
    ),
    status_code=status.HTTP_201_CREATED,
    response_model=ReviewOut,
    dependencies=[idempotent("reviews.create")],
)
async def review_booking(
    booking_id: uuid.UUID, body: ReviewCreate, user: TravelerUser, session: SessionDep
) -> ReviewOut:
    return ReviewOut.model_validate(await ReviewService(session).create(user, booking_id, body))


@public_router.get(
    "/tours/{tour_id}/reviews",
    response_model=Page[PublicReviewOut],
    dependencies=[cache_public()],
)
async def list_tour_reviews(
    tour_id: uuid.UUID, session: SessionDep, page: PageParamsDep
) -> Page[PublicReviewOut]:
    rows, next_cursor = await ReviewService(session).list_public(tour_id, page)
    return Page[PublicReviewOut](
        items=[PublicReviewOut.build(r) for r in rows],
        page=PageInfo(limit=page.limit, next_cursor=next_cursor),
    )


@admin_router.get("", response_model=AdminPage[AdminReviewOut])
async def list_reviews_for_admin(
    _: AdminUser,
    session: SessionDep,
    page: PageParamsDep,
    status: ReviewStatus | None = None,
    tour_id: uuid.UUID | None = None,
    rating: Annotated[int | None, Query(ge=1, le=5)] = None,
) -> AdminPage[AdminReviewOut]:
    filters = ReviewFilters(status=status, tour_id=tour_id, rating=rating)
    service = ReviewService(session)
    rows, next_cursor = await service.list_page(filters, page)
    total = await service.repo.count(filters)
    return AdminPage[AdminReviewOut](
        items=[AdminReviewOut.model_validate(r) for r in rows],
        page=AdminPageInfo(limit=page.limit, next_cursor=next_cursor, total=total),
    )


@admin_router.post(
    "/{review_id}/hide",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=AdminReviewOut,
)
async def hide_review(
    review_id: uuid.UUID, admin: AdminUser, session: SessionDep, request: Request
) -> AdminReviewOut:
    service = ReviewService(session)
    review = await service.moderate(review_id, ReviewStatus.hidden, admin, request)
    return AdminReviewOut.model_validate(review)


@admin_router.post(
    "/{review_id}/restore",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=AdminReviewOut,
)
async def restore_review(
    review_id: uuid.UUID, admin: AdminUser, session: SessionDep, request: Request
) -> AdminReviewOut:
    service = ReviewService(session)
    review = await service.moderate(review_id, ReviewStatus.visible, admin, request)
    return AdminReviewOut.model_validate(review)
