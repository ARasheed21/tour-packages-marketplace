import uuid
from typing import Annotated

from fastapi import APIRouter, Header, Request, status

from app.core import rate_limit
from app.core.deps import SessionDep, TravelerUser
from app.core.pagination import Page, PageInfo, PageParamsDep
from app.core.rate_limit import RateLimiterDep
from app.modules.bookings.models import BookingStatus
from app.modules.bookings.repository import BookingFilters
from app.modules.bookings.schemas import BookingCreate, BookingOut
from app.modules.bookings.service import BookingService

traveler_router = APIRouter(tags=["bookings"])

IdempotencyKey = Annotated[
    str | None,
    Header(
        min_length=1,
        max_length=255,
        pattern=r"^[\x21-\x7e]+$",
        description="A unique value per booking attempt, such as a UUID. Sending the same "
        "request again with the same key returns the first booking instead of a second one.",
    ),
]


@traveler_router.post("/bookings", status_code=status.HTTP_201_CREATED, response_model=BookingOut)
async def create_booking(
    body: BookingCreate,
    user: TravelerUser,
    session: SessionDep,
    limiter: RateLimiterDep,
    request: Request,
    idempotency_key: IdempotencyKey = None,
) -> BookingOut:
    limiter.hit(rate_limit.BOOKING_CREATE, "booking", str(user.id))
    booking = await BookingService(session).create(user, body, request, idempotency_key)
    return BookingOut.model_validate(booking)


@traveler_router.get("/me/bookings", response_model=Page[BookingOut])
async def list_my_bookings(
    user: TravelerUser,
    session: SessionDep,
    page: PageParamsDep,
    status: BookingStatus | None = None,
) -> Page[BookingOut]:
    filters = BookingFilters(traveler_id=user.id, status=status)
    rows, next_cursor = await BookingService(session).list_page(filters, page)
    return Page[BookingOut](
        items=[BookingOut.model_validate(b) for b in rows],
        page=PageInfo(limit=page.limit, next_cursor=next_cursor),
    )


@traveler_router.get("/bookings/{booking_id}", response_model=BookingOut)
async def get_my_booking(
    booking_id: uuid.UUID, user: TravelerUser, session: SessionDep
) -> BookingOut:
    booking = await BookingService(session).get_for_traveler(user, booking_id)
    return BookingOut.model_validate(booking)
