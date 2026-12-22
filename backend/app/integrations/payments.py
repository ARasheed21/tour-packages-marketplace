"""The marketplace side of the payments module: what is paid for is a booking, the payer its
traveler, and who is owed the provider's profile. And the routes to pay one."""

import uuid
from collections.abc import Callable, Sequence

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import rate_policies
from app.contracts.payments import Money, Payable, Payer, PaymentMode, RefundReason
from app.core.clock import utc_now
from app.core.config import Settings
from app.core.deps import AdminUser, SessionDep, TravelerUser
from app.core.error_catalog import documents
from app.core.errors import NotFoundError
from app.core.metrics import Metrics
from app.gateway import RateLimiterDep, ResilientClient, RetryPolicy
from app.integrations.gateway import API_PREFIX, PAYMENT_CALLBACK_PATH
from app.modules.audit.service import record
from app.modules.bookings.closing import close_unpaid
from app.modules.bookings.events import publish_refund
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.penalty import cancellation_now
from app.modules.bookings.repository import BookingRepository
from app.modules.bookings.schemas import (
    BookingPaymentLink,
    BookingPaymentOut,
    BookingPaymentStart,
)
from app.modules.bookings.service import BookingService
from app.modules.bookings.states import BookingAction
from app.modules.bookings.workflow import PAYMENT_REFERENCE, apply_action
from app.modules.payments import api as payments_api
from app.modules.payments.api import AdminPaymentOut, PaymentsContext, PaymentsDep, Settled
from app.modules.payments.gateways.fake import FakeGateway, FixedRate
from app.modules.payments.gateways.paymob import PaymobGateway
from app.modules.payments.ports import Alert, PaymentGateway, RateSource
from app.modules.payments.rates import OpenExchangeRates
from app.modules.tours.models import Tour

BOOKING = PAYMENT_REFERENCE

Sessions = async_sessionmaker[AsyncSession]


# --- what is paid for ------------------------------------------------------------------------


def payable_of(booking: Booking, tour: Tour) -> Payable:
    return Payable(
        reference_type=BOOKING,
        reference_id=booking.id,
        payer_id=booking.traveler_id,
        payee_id=tour.provider_id,
        price=Money(amount_minor=int(booking.total_price * 100), currency=booking.currency),
        description=tour.title,
        due_at=booking.payment_due_at,
        commission_percent=booking.commission_percent or 0,
        payer=Payer(
            name=booking.contact_name, email=booking.contact_email, phone=booking.contact_phone
        ),
        open=booking.status is BookingStatus.awaiting_payment,
    )


class BookingPayables:
    async def find(
        self, session: AsyncSession, reference_type: str, reference_id: uuid.UUID
    ) -> Payable | None:
        if reference_type != BOOKING:
            return None
        booking = await BookingRepository(session).get(reference_id)
        return payable_of(booking, booking.tour) if booking is not None else None

    async def lock(
        self, session: AsyncSession, reference_type: str, reference_id: uuid.UUID
    ) -> Payable | None:
        """Tour, date and booking, in the marketplace's order. The payment comes after them."""
        if reference_type != BOOKING:
            return None
        booking = await session.get(Booking, reference_id)
        if booking is None:
            return None
        tour, _, booking = await BookingRepository(session).lock_for_change(booking)
        return payable_of(booking, tour)

    async def confirm(self, session: AsyncSession, payable: Payable, paid: Money) -> None:
        await apply_action(
            session,
            await session.get_one(Booking, payable.reference_id),
            BookingAction.confirm_payment,
            actor_id=None,
            request=None,
            audit_reason="payment_received",
            paid=paid,
        )

    async def refund_changed(
        self,
        session: AsyncSession,
        reference_type: str,
        reference_id: uuid.UUID,
        amount: Money,
        reason: RefundReason,
        *,
        done: bool,
    ) -> None:
        booking = await session.get(Booking, reference_id)
        if reference_type == BOOKING and booking is not None:
            await publish_refund(session, booking, amount, reason, done=done)

    async def names(
        self, session: AsyncSession, reference_type: str, reference_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, str]:
        if reference_type != BOOKING:
            return {}
        stmt = (
            select(Booking.id, Booking.contact_name, Tour.title)
            .join(Tour, Tour.id == Booking.tour_id)
            .where(Booking.id.in_(reference_ids))
        )
        rows = (await session.execute(stmt)).all()
        return {booking_id: f"{contact}, {title}" for booking_id, contact, title in rows}


# --- the context -----------------------------------------------------------------------------


def _gateway(settings: Settings, metrics: Metrics | None) -> PaymentGateway | None:
    if settings.payments == "off":
        return None
    if settings.payments_gateway == "fake":
        return FakeGateway(f"{settings.site_url}{API_PREFIX}/payments/fake/{{order_id}}")
    keys = (
        settings.paymob_secret_key,
        settings.paymob_public_key,
        settings.paymob_api_key,
        settings.paymob_hmac_secret,
    )
    secret, public, api, signing = (key.get_secret_value().strip() if key else "" for key in keys)
    return PaymobGateway(
        # Under the request's own 15 seconds, so a slow answer is still handled.
        ResilientClient("paymob", timeout=9.0, retry=RetryPolicy(attempts=1), metrics=metrics),
        secret_key=secret,
        public_key=public,
        api_key=api,
        hmac_secret=signing,
        integration_ids=settings.paymob_integrations,
    )


def _rates(settings: Settings, metrics: Metrics | None) -> RateSource:
    if settings.payments_gateway == "fake":
        return FixedRate()
    return OpenExchangeRates(
        ResilientClient("rates", timeout=5.0, retry=RetryPolicy(attempts=1), metrics=metrics)
    )


def payments_context(
    settings: Settings,
    metrics: Metrics | None,
    alert: Alert,
    wake: Callable[[], None] = lambda: None,
) -> PaymentsContext:
    def return_url(payable: Payable) -> str:
        return f"{settings.site_url}/account/bookings/{payable.reference_id}/payment?returned=1"

    return PaymentsContext(
        mode=None if settings.payments == "off" else PaymentMode(settings.payments),
        gateway=_gateway(settings, metrics),
        payables=BookingPayables(),
        rates=_rates(settings, metrics),
        # The website's address: the API's own one may be locked (ORIGIN_LOCK).
        callback_url=f"{settings.site_url}{PAYMENT_CALLBACK_PATH}",
        return_url=return_url,
        alert=alert,
        audit=record,
        metrics=metrics,
        wake=wake,
    )


async def expire_unpaid(
    sessions: Sessions, payments: PaymentsContext, *, seconds: float = 20.0
) -> list[uuid.UUID]:
    """The job payment_timeouts. It also runs while payments are off: bookings that wait for a
    payment nobody can make any more must not hold their places for ever."""

    async def ask(session: AsyncSession, booking_id: uuid.UUID) -> Settled:
        return await payments_api.ask(session, payments, BOOKING, booking_id, "job")

    return await close_unpaid(
        sessions,
        ask,
        grace=payments_api.GRACE,
        give_up=payments_api.PATIENCE,
        seconds=seconds,
    )


# --- routes ----------------------------------------------------------------------------------

booking_payments_router = APIRouter(prefix="/bookings/{booking_id}/payment", tags=["bookings"])
booking_payments_admin_router = APIRouter(
    prefix="/admin/bookings/{booking_id}/payment", tags=["admin: payments"]
)


async def _own(session: AsyncSession, user: TravelerUser, booking_id: uuid.UUID) -> Booking:
    booking = await BookingService(session).get_for_traveler(user, booking_id)
    if not booking.payment_required:
        raise NotFoundError("This booking isn't paid online.")
    return booking


async def _out(
    session: AsyncSession, payments: PaymentsContext, user: TravelerUser, booking_id: uuid.UUID
) -> BookingPaymentOut:
    booking = await _own(session, user, booking_id)
    view = await payments_api.view(session, payments, payable_of(booking, booking.tour))
    if view is None:
        raise payments_api.unavailable()
    now = cancellation_now(booking, utc_now())
    refund = payments_api.refund_if_cancelled(view, int(now.penalty_amount * 100)) if now else None
    return BookingPaymentOut.build(
        booking, view, (now.penalty_amount, refund) if now and refund else None
    )


async def _limit_start(user: TravelerUser, limiter: RateLimiterDep, request: Request) -> None:
    await limiter.hit(rate_policies.PAYMENT_START, str(user.id), request=request)


async def _limit_check(user: TravelerUser, limiter: RateLimiterDep, request: Request) -> None:
    await limiter.hit(rate_policies.PAYMENT_CHECK, str(user.id), request=request)


@booking_payments_router.get(
    "", responses=documents("PAYMENT_UNAVAILABLE"), response_model=BookingPaymentOut
)
async def get_booking_payment(
    booking_id: uuid.UUID, user: TravelerUser, session: SessionDep, payments: PaymentsDep
) -> BookingPaymentOut:
    """What the booking costs and whether it is paid. 404 for one that isn't paid online."""
    return await _out(session, payments, user, booking_id)


@booking_payments_router.post(
    "",
    responses=documents(
        "PAYMENT_NOT_DUE",
        "PAYMENT_DEADLINE_PASSED",
        "PAYMENT_STARTING",
        "PAYMENT_UNAVAILABLE",
        "PHONE_REQUIRED",
        "RATE_LIMITED",
    ),
    response_model=BookingPaymentLink,
    dependencies=[Depends(_limit_start)],
)
async def start_booking_payment(
    booking_id: uuid.UUID,
    user: TravelerUser,
    session: SessionDep,
    payments: PaymentsDep,
    body: BookingPaymentStart | None = None,
) -> BookingPaymentLink:
    """The link to the payment company's page. Asking again gives the same link for some minutes,
    so two tabs can't pay twice, and it needs no Idempotency-Key."""
    body = body or BookingPaymentStart()
    booking = await _own(session, user, booking_id)
    if (
        body.phone is not None
        and booking.contact_phone is None
        and booking.status is BookingStatus.awaiting_payment
    ):
        await BookingRepository(session).set_phone(booking.id, body.phone)
        await session.commit()
        booking = await _own(session, user, booking_id)
    payable = payable_of(booking, booking.tour)
    url = await payments_api.start(session, payments, payable, fresh=body.fresh)
    return BookingPaymentLink(url=url)


@booking_payments_router.post(
    "/check",
    responses=documents("PAYMENT_UNAVAILABLE", "RATE_LIMITED"),
    response_model=BookingPaymentOut,
    dependencies=[Depends(_limit_check)],
)
async def check_booking_payment(
    booking_id: uuid.UUID, user: TravelerUser, session: SessionDep, payments: PaymentsDep
) -> BookingPaymentOut:
    """Ask the payment company now, for when its message is late. What the traveler's browser
    says about the payment never counts."""
    booking = await _own(session, user, booking_id)
    await payments_api.ask(session, payments, BOOKING, booking.id, "check")
    return await _out(session, payments, user, booking_id)


@booking_payments_admin_router.get("", response_model=AdminPaymentOut)
async def get_booking_payment_for_admin(
    booking_id: uuid.UUID, _: AdminUser, session: SessionDep
) -> AdminPaymentOut:
    """The payment and its attempts, with the numbers that find them in the payment company's
    dashboard. 404 when nobody has tried to pay."""
    found = await payments_api.admin_view(session, BOOKING, booking_id)
    if found is None:
        raise NotFoundError("Nobody has tried to pay this booking online.")
    return found
