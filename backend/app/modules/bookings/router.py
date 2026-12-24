import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app import rate_policies
from app.core.deps import (
    AdminUser,
    ApprovedProvider,
    ProviderUser,
    SessionDep,
    TravelerUser,
    idempotency_header,
)
from app.core.error_catalog import UNAPPROVED, documents
from app.core.pagination import AdminPage, AdminPageInfo, Page, PageInfo, PageParamsDep
from app.gateway import RateLimiterDep, idempotent
from app.modules.bookings.models import BookingStatus, CancelledBy
from app.modules.bookings.repository import BookingFilters
from app.modules.bookings.schemas import (
    AdminBookingOut,
    AdminBookingUpdate,
    BookingAccept,
    BookingCancel,
    BookingCreate,
    BookingOut,
    BookingProblemReport,
    BookingReject,
    ProviderBookingCancel,
    ProviderBookingOut,
)
from app.modules.bookings.service import BookingService
from app.modules.payments.api import PaymentsDep
from app.modules.settings.service import load_settings
from app.modules.tours.service import provider_id_of

traveler_router = APIRouter(tags=["bookings"])
provider_router = APIRouter(prefix="/provider/bookings", tags=["provider: bookings"])
admin_router = APIRouter(prefix="/admin/bookings", tags=["admin: bookings"])

IdempotencyKey = Annotated[
    str | None,
    idempotency_header(
        "A unique value per booking attempt, such as a UUID. Sending the same "
        "request again with the same key returns the first booking instead of a second one."
    ),
]


async def _limit_bookings(user: TravelerUser, limiter: RateLimiterDep, request: Request) -> None:
    await limiter.hit(rate_policies.BOOKING_CREATE, str(user.id), request=request)


@traveler_router.post(
    "/bookings",
    responses=documents(
        "NOT_FOUND",
        "CANCELLATION_POLICY_CHANGED",
        "IDEMPOTENCY_CONFLICT",
        "INSUFFICIENT_CAPACITY",
        "TOO_MANY_OPEN_REQUESTS",
        "DATE_ALREADY_REQUESTED",
        "PRICE_CHANGED",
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
    payments: PaymentsDep,
    idempotency_key: IdempotencyKey = None,
) -> BookingOut:
    booking = await BookingService(session).create(
        user, body, request, idempotency_key, payments_on=payments.on
    )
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
    responses=documents(
        "CANCELLATION_WINDOW_CLOSED", "CANCELLATION_PENALTY_CHANGED", "INVALID_STATE_TRANSITION"
    ),
    response_model=BookingOut,
)
async def cancel_my_booking(
    booking_id: uuid.UUID,
    user: TravelerUser,
    session: SessionDep,
    request: Request,
    body: BookingCancel | None = None,
) -> BookingOut:
    """A request that isn't accepted or paid yet is always free to cancel. An accepted booking
    can be cancelled until the tour starts, for the penalty in `cancellation_now`: send its
    amount as `confirmed_penalty`."""
    body = body or BookingCancel()
    booking = await BookingService(session).cancel_own(
        user, booking_id, body.reason, request, body.confirmed_penalty
    )
    return BookingOut.build(booking, await load_settings(session))


async def _limit_reports(user: TravelerUser, limiter: RateLimiterDep, request: Request) -> None:
    await limiter.hit(rate_policies.PROBLEM_REPORT, str(user.id), request=request)


@traveler_router.post(
    "/bookings/{booking_id}/report-problem",
    responses=documents(
        "PROBLEM_WINDOW_CLOSED",
        "TOUR_NOT_STARTED",
        "INVALID_STATE_TRANSITION",
        "RATE_LIMITED",
        "IDEMPOTENCY_IN_PROGRESS",
        "IDEMPOTENCY_KEY_REUSED",
    ),
    response_model=BookingOut,
    dependencies=[Depends(_limit_reports), idempotent("bookings.report_problem")],
)
async def report_problem(
    booking_id: uuid.UUID,
    body: BookingProblemReport,
    user: TravelerUser,
    session: SessionDep,
    request: Request,
) -> BookingOut:
    """Something went wrong with a trip: it stops the booking from completing by itself, and
    our team looks at it. Open on an accepted booking from the start of the tour until it
    would complete, and for 14 days after it was closed, unless our team completed it.
    Reporting again while it is held changes nothing."""
    booking = await BookingService(session).report_problem(user, booking_id, body.note, request)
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
    settings = await load_settings(session)
    return Page[ProviderBookingOut](
        items=[ProviderBookingOut.build(b, settings) for b in rows],
        page=PageInfo(limit=page.limit, next_cursor=next_cursor),
    )


@provider_router.get("/{booking_id}", response_model=ProviderBookingOut)
async def get_provider_booking(
    booking_id: uuid.UUID, user: ProviderUser, session: SessionDep
) -> ProviderBookingOut:
    booking = await BookingService(session).get_for_provider(user, booking_id)
    return ProviderBookingOut.build(booking, await load_settings(session))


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
    body: BookingAccept | None = None,
) -> ProviderBookingOut:
    note = body.note if body else None
    booking = await BookingService(session).accept(user, booking_id, note, request)
    return ProviderBookingOut.build(booking, await load_settings(session))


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
) -> ProviderBookingOut:
    booking = await BookingService(session).reject(user, booking_id, body.note, request)
    return ProviderBookingOut.build(booking, await load_settings(session))


async def _limit_cancellations(
    user: ApprovedProvider, limiter: RateLimiterDep, request: Request
) -> None:
    await limiter.hit(rate_policies.PROVIDER_CANCEL, str(user.id), request=request)


@provider_router.post(
    "/{booking_id}/cancel",
    responses=documents(
        *UNAPPROVED, "CANCELLATION_WINDOW_CLOSED", "INVALID_STATE_TRANSITION", "RATE_LIMITED"
    ),
    response_model=ProviderBookingOut,
    dependencies=[Depends(_limit_cancellations)],
)
async def cancel_booking_as_provider(
    booking_id: uuid.UUID,
    body: ProviderBookingCancel,
    user: ApprovedProvider,
    session: SessionDep,
    request: Request,
) -> ProviderBookingOut:
    """Cancel an accepted booking before its tour starts, also while it waits for its payment.
    It costs the traveler nothing, whatever the policy says. A pending request can't be
    cancelled: reject it."""
    booking = await BookingService(session).cancel_as_provider(
        user, booking_id, body.reason, request
    )
    return ProviderBookingOut.build(booking, await load_settings(session))


@provider_router.post(
    "/{booking_id}/complete",
    responses=documents(
        *UNAPPROVED,
        "INVALID_STATE_TRANSITION",
        "TOUR_NOT_STARTED",
        "TOUR_NOT_ENDED",
        "COMPLETION_HELD",
    ),
    response_model=ProviderBookingOut,
)
async def complete_booking(
    booking_id: uuid.UUID, user: ApprovedProvider, session: SessionDep, request: Request
) -> ProviderBookingOut:
    booking = await BookingService(session).complete(user, booking_id, request)
    return ProviderBookingOut.build(booking, await load_settings(session))


@provider_router.post(
    "/{booking_id}/no-show",
    responses=documents(*UNAPPROVED, "INVALID_STATE_TRANSITION", "TOUR_NOT_STARTED"),
    response_model=ProviderBookingOut,
)
async def mark_no_show(
    booking_id: uuid.UUID, user: ApprovedProvider, session: SessionDep, request: Request
) -> ProviderBookingOut:
    """The traveler didn't come. Possible once the tour has started, while it is accepted."""
    booking = await BookingService(session).no_show(user, booking_id, request)
    return ProviderBookingOut.build(booking, await load_settings(session))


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
    cancelled_by: CancelledBy | None = None,
    held: Annotated[
        bool | None,
        Query(description="true: only bookings a traveler reported a problem with."),
    ] = None,
) -> AdminPage[AdminBookingOut]:
    filters = BookingFilters(
        status=status,
        provider_id=provider_id,
        traveler_id=traveler_id,
        tour_id=tour_id,
        date_from=date_from,
        date_to=date_to,
        cancelled_by=cancelled_by,
        held=held,
    )
    service = BookingService(session)
    rows, next_cursor = await service.list_page(filters, page)
    total = await service.repo.count(filters)
    settings = await load_settings(session)
    return AdminPage[AdminBookingOut](
        items=[AdminBookingOut.build(b, settings) for b in rows],
        page=AdminPageInfo(limit=page.limit, next_cursor=next_cursor, total=total),
    )


@admin_router.get("/{booking_id}", response_model=AdminBookingOut)
async def get_booking_for_admin(
    booking_id: uuid.UUID, _: AdminUser, session: SessionDep
) -> AdminBookingOut:
    booking = await BookingService(session).get_for_admin(booking_id)
    return AdminBookingOut.build(booking, await load_settings(session))


@admin_router.patch(
    "/{booking_id}",
    responses=documents(
        "INVALID_STATE_TRANSITION", "TOUR_NOT_STARTED", "REVIEW_EXISTS_FOR_BOOKING"
    ),
    response_model=AdminBookingOut,
)
async def update_booking_as_admin(
    booking_id: uuid.UUID,
    body: AdminBookingUpdate,
    admin: AdminUser,
    session: SessionDep,
    request: Request,
) -> AdminBookingOut:
    """Cancel, complete or mark a no-show (also to correct one into the other), or end a
    traveler's problem report with `{"hold": false}`. Each of these ends the report."""
    booking = await BookingService(session).update_as_admin(admin, booking_id, body, request)
    return AdminBookingOut.build(booking, await load_settings(session))
