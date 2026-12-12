import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, status

from app.core import rate_limit
from app.core.deps import (
    AdminUser,
    ApprovedProvider,
    EmailSenderDep,
    ProviderUser,
    SessionDep,
    TravelerUser,
)
from app.core.email import EmailSender, send_quietly
from app.core.error_catalog import UNAPPROVED, documents
from app.core.pagination import AdminPage, AdminPageInfo, Page, PageInfo, PageParamsDep
from app.core.rate_limit import RateLimiterDep
from app.modules.bookings.models import BookingStatus
from app.modules.bookings.repository import BookingFilters
from app.modules.bookings.schemas import (
    AdminBookingOut,
    AdminBookingUpdate,
    BookingAccept,
    BookingCancel,
    BookingCreate,
    BookingOut,
    BookingReject,
    ProviderBookingOut,
)
from app.modules.bookings.service import BookingService
from app.modules.settings.service import load_settings
from app.modules.tours.service import provider_id_of

traveler_router = APIRouter(tags=["bookings"])
provider_router = APIRouter(prefix="/provider/bookings", tags=["provider: bookings"])
admin_router = APIRouter(prefix="/admin/bookings", tags=["admin: bookings"])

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


def _send_later(tasks: BackgroundTasks, service: BookingService, sender: EmailSender) -> None:
    """After the response, because an email can take seconds."""
    if service.emails:
        # The session stays open until these tasks are done, so first give its connection back.
        tasks.add_task(service.session.commit)
        tasks.add_task(send_quietly, sender, *service.emails)


async def _limit_bookings(user: TravelerUser, limiter: RateLimiterDep) -> None:
    limiter.hit(rate_limit.BOOKING_CREATE, "booking", str(user.id))


@traveler_router.post(
    "/bookings",
    responses=documents(
        "NOT_FOUND",
        "IDEMPOTENCY_CONFLICT",
        "INSUFFICIENT_CAPACITY",
        "TOO_MANY_OPEN_REQUESTS",
        "TOUR_DATE_UNAVAILABLE",
        "GROUP_TOO_LARGE",
        "RATE_LIMITED",
    ),
    status_code=status.HTTP_201_CREATED,
    response_model=BookingOut,
    dependencies=[Depends(_limit_bookings)],
)
async def create_booking(
    body: BookingCreate,
    user: TravelerUser,
    session: SessionDep,
    request: Request,
    sender: EmailSenderDep,
    tasks: BackgroundTasks,
    idempotency_key: IdempotencyKey = None,
) -> BookingOut:
    service = BookingService(session)
    booking = await service.create(user, body, request, idempotency_key)
    _send_later(tasks, service, sender)
    return BookingOut.build(booking, await load_settings(session))


@traveler_router.get("/me/bookings", response_model=Page[BookingOut])
async def list_my_bookings(
    user: TravelerUser,
    session: SessionDep,
    page: PageParamsDep,
    status: BookingStatus | None = None,
) -> Page[BookingOut]:
    filters = BookingFilters(traveler_id=user.id, status=status)
    rows, next_cursor = await BookingService(session).list_page(filters, page)
    settings = await load_settings(session)
    return Page[BookingOut](
        items=[BookingOut.build(b, settings) for b in rows],
        page=PageInfo(limit=page.limit, next_cursor=next_cursor),
    )


@traveler_router.get("/bookings/{booking_id}", response_model=BookingOut)
async def get_my_booking(
    booking_id: uuid.UUID, user: TravelerUser, session: SessionDep
) -> BookingOut:
    booking = await BookingService(session).get_for_traveler(user, booking_id)
    return BookingOut.build(booking, await load_settings(session))


@traveler_router.post(
    "/bookings/{booking_id}/cancel",
    responses=documents("CANCELLATION_WINDOW_CLOSED", "INVALID_STATE_TRANSITION"),
    response_model=BookingOut,
)
async def cancel_my_booking(
    booking_id: uuid.UUID,
    user: TravelerUser,
    session: SessionDep,
    request: Request,
    body: BookingCancel | None = None,
) -> BookingOut:
    reason = body.reason if body else None
    booking = await BookingService(session).cancel_own(user, booking_id, reason, request)
    return BookingOut.build(booking, await load_settings(session))


# --- provider ------------------------------------------------------------------

DateFrom = Annotated[dt.date | None, Query(description="Tour date, first day included.")]
DateTo = Annotated[dt.date | None, Query(description="Tour date, last day included.")]


@provider_router.get("", response_model=Page[ProviderBookingOut])
async def list_provider_bookings(
    user: ProviderUser,
    session: SessionDep,
    page: PageParamsDep,
    status: BookingStatus | None = None,
    tour_id: uuid.UUID | None = None,
    date_from: DateFrom = None,
    date_to: DateTo = None,
) -> Page[ProviderBookingOut]:
    filters = BookingFilters(
        provider_id=provider_id_of(user),
        status=status,
        tour_id=tour_id,
        date_from=date_from,
        date_to=date_to,
    )
    rows, next_cursor = await BookingService(session).list_page(filters, page)
    return Page[ProviderBookingOut](
        items=[ProviderBookingOut.build(b) for b in rows],
        page=PageInfo(limit=page.limit, next_cursor=next_cursor),
    )


@provider_router.get("/{booking_id}", response_model=ProviderBookingOut)
async def get_provider_booking(
    booking_id: uuid.UUID, user: ProviderUser, session: SessionDep
) -> ProviderBookingOut:
    booking = await BookingService(session).get_for_provider(user, booking_id)
    return ProviderBookingOut.build(booking)


@provider_router.post(
    "/{booking_id}/accept",
    responses=documents(*UNAPPROVED, "INVALID_STATE_TRANSITION", "TOUR_DATE_PASSED"),
    response_model=ProviderBookingOut,
)
async def accept_booking(
    booking_id: uuid.UUID,
    user: ApprovedProvider,
    session: SessionDep,
    request: Request,
    sender: EmailSenderDep,
    tasks: BackgroundTasks,
    body: BookingAccept | None = None,
) -> ProviderBookingOut:
    note = body.note if body else None
    service = BookingService(session)
    booking = await service.accept(user, booking_id, note, request)
    _send_later(tasks, service, sender)
    return ProviderBookingOut.build(booking)


@provider_router.post(
    "/{booking_id}/reject",
    responses=documents(*UNAPPROVED, "INVALID_STATE_TRANSITION"),
    response_model=ProviderBookingOut,
)
async def reject_booking(
    booking_id: uuid.UUID,
    body: BookingReject,
    user: ApprovedProvider,
    session: SessionDep,
    request: Request,
    sender: EmailSenderDep,
    tasks: BackgroundTasks,
) -> ProviderBookingOut:
    service = BookingService(session)
    booking = await service.reject(user, booking_id, body.note, request)
    _send_later(tasks, service, sender)
    return ProviderBookingOut.build(booking)


@provider_router.post(
    "/{booking_id}/complete",
    responses=documents(*UNAPPROVED, "INVALID_STATE_TRANSITION", "TOUR_DATE_NOT_REACHED"),
    response_model=ProviderBookingOut,
)
async def complete_booking(
    booking_id: uuid.UUID, user: ApprovedProvider, session: SessionDep, request: Request
) -> ProviderBookingOut:
    booking = await BookingService(session).complete(user, booking_id, request)
    return ProviderBookingOut.build(booking)


# --- admin ---------------------------------------------------------------------


@admin_router.get("", response_model=AdminPage[AdminBookingOut])
async def list_bookings_for_admin(
    _: AdminUser,
    session: SessionDep,
    page: PageParamsDep,
    status: BookingStatus | None = None,
    provider_id: uuid.UUID | None = None,
    traveler_id: uuid.UUID | None = None,
    tour_id: uuid.UUID | None = None,
    date_from: DateFrom = None,
    date_to: DateTo = None,
) -> AdminPage[AdminBookingOut]:
    filters = BookingFilters(
        status=status,
        provider_id=provider_id,
        traveler_id=traveler_id,
        tour_id=tour_id,
        date_from=date_from,
        date_to=date_to,
    )
    service = BookingService(session)
    rows, next_cursor = await service.list_page(filters, page)
    total = await service.repo.count(filters)
    return AdminPage[AdminBookingOut](
        items=[AdminBookingOut.model_validate(b) for b in rows],
        page=AdminPageInfo(limit=page.limit, next_cursor=next_cursor, total=total),
    )


@admin_router.get("/{booking_id}", response_model=AdminBookingOut)
async def get_booking_for_admin(
    booking_id: uuid.UUID, _: AdminUser, session: SessionDep
) -> AdminBookingOut:
    return AdminBookingOut.model_validate(await BookingService(session).get_for_admin(booking_id))


@admin_router.patch(
    "/{booking_id}",
    responses=documents("INVALID_STATE_TRANSITION", "TOUR_DATE_NOT_REACHED"),
    response_model=AdminBookingOut,
)
async def update_booking_as_admin(
    booking_id: uuid.UUID,
    body: AdminBookingUpdate,
    admin: AdminUser,
    session: SessionDep,
    request: Request,
) -> AdminBookingOut:
    booking = await BookingService(session).update_as_admin(admin, booking_id, body, request)
    return AdminBookingOut.model_validate(booking)
