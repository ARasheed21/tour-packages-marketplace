"""The marketplace side of the payments module: what is paid for is a booking, the payer its
traveler, and who is owed the provider's profile. And the routes to pay one."""

import uuid
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Annotated, Self

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import ColumnElement, Select, SQLColumnExpression, exists, false, literal, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app import rate_policies
from app.contracts.events import PayoutDetailsChangedData
from app.contracts.payments import (
    Closing,
    EarningState,
    Money,
    Payable,
    Payer,
    PaymentMode,
    RefundReason,
)
from app.core.clock import utc_now
from app.core.config import Settings
from app.core.deps import AdminUser, ProviderUser, SessionDep, TravelerUser
from app.core.error_catalog import documents
from app.core.errors import ForbiddenError, NotFoundError
from app.core.metrics import Metrics
from app.core.outbox import publish
from app.core.pagination import Page, PageInfo, PageParamsDep, id_from_cursor, split_page
from app.core.schemas import dialable
from app.gateway import RateLimiterDep, ResilientClient, RetryPolicy
from app.integrations.gateway import API_PREFIX, PAYMENT_CALLBACK_PATH
from app.integrations.payouts import ProviderPayees
from app.modules.audit.service import record
from app.modules.auth.service import confirm_password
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
from app.modules.bookings.workflow import PAYMENT_REFERENCE, apply_action, closing_of
from app.modules.payments import api as payments_api
from app.modules.payments.api import (
    AdminPaymentOut,
    BalanceOut,
    BankAccountOut,
    Earning,
    EarningOut,
    PaymentsContext,
    PaymentsDep,
    PayoutDetailsIn,
    Settled,
)
from app.modules.payments.gateways.fake import FakeGateway, FixedRate
from app.modules.payments.gateways.paymob import PaymobGateway
from app.modules.payments.ports import Alert, PaymentGateway, RateSource
from app.modules.payments.rates import OpenExchangeRates
from app.modules.payments.vault import Vault
from app.modules.providers.events import provider_recipient
from app.modules.providers.service import ProviderService
from app.modules.settings.service import load_settings
from app.modules.tours.models import Tour
from app.modules.users.models import ApprovalStatus, ProviderProfile, User

BOOKING = PAYMENT_REFERENCE

SITE_NAME = "Tour Packages"  # as in frontend/src/lib/use-document-title.ts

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
            name=booking.contact_name,
            email=booking.contact_email,
            phone=dialable(booking.contact_phone),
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

    async def closing(
        self, session: AsyncSession, reference_type: str, reference_id: uuid.UUID
    ) -> Closing | None:
        booking = await session.get(Booking, reference_id, populate_existing=True)
        if reference_type != BOOKING or booking is None:
            return None
        return closing_of(booking, await load_settings(session))

    def closed(
        self, reference_type: str, reference_id: SQLColumnExpression[uuid.UUID]
    ) -> ColumnElement[bool]:
        if reference_type != BOOKING:
            return false()
        S = BookingStatus
        over = Booking.status.in_((S.cancelled, S.completed, S.no_show))
        return exists().where(Booking.id == reference_id, over)

    def on_hold(self, reference_type: str) -> Select[uuid.UUID]:
        """The traveler reported a problem, and our team hasn't decided yet."""
        held = Booking.completion_held_at.is_not(None)
        return select(Booking.id).where(held, literal(reference_type == BOOKING))

    async def frozen(self, session: AsyncSession, payee_id: uuid.UUID) -> bool:
        provider = await session.get(ProviderProfile, payee_id)
        return provider is None or provider.approval_status is ApprovalStatus.suspended

    async def payout_details_changed(
        self, session: AsyncSession, payee_id: uuid.UUID, last4: str, paused_until: datetime
    ) -> None:
        provider = await provider_recipient(session, payee_id)
        data = PayoutDetailsChangedData(
            provider_id=payee_id, last4=last4, paused_until=paused_until, provider=provider
        )
        await publish(session, data, actor_id=provider.user_id)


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
        payees=ProviderPayees(),
        rates=_rates(settings, metrics),
        # The website's address: the API's own one may be locked (ORIGIN_LOCK).
        callback_url=f"{settings.site_url}{PAYMENT_CALLBACK_PATH}",
        return_url=return_url,
        alert=alert,
        audit=record,
        metrics=metrics,
        wake=wake,
        vault=Vault(settings.payout_details_keys),
        payee_type="provider",
        business_name=SITE_NAME,
    )


async def look_after_payments(sessions: Sessions, payments: PaymentsContext) -> None:
    """What the background loop does for payments, every few minutes."""
    await expire_unpaid(sessions, payments)
    await payments_api.ask_about_ended(sessions, payments)
    await payments_api.catch_up(sessions, payments)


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
        and dialable(booking.contact_phone) is None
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


# --- what a provider has earned ----------------------------------------------------------------

earnings_router = APIRouter(prefix="/provider", tags=["provider: earnings"])
earnings_admin_router = APIRouter(prefix="/admin/providers/{provider_id}", tags=["admin: payments"])


class ProviderEarningOut(EarningOut):
    booking_id: uuid.UUID
    outcome: BookingStatus = Field(description="completed, no_show or cancelled.")
    contact_name: str
    tour_title: str

    @classmethod
    def build(cls, earning: Earning, booking: Booking) -> Self:
        return cls.model_validate(
            EarningOut.values(earning)
            | {
                "booking_id": booking.id,
                "outcome": booking.status,
                "contact_name": booking.contact_name,
                "tour_title": booking.tour.title,
            }
        )


def _business(user: User) -> ProviderProfile:
    if user.provider_profile is None:  # every provider user is created with a profile
        raise NotFoundError("Provider profile not found.")
    return user.provider_profile


def _refuse_suspended(provider: ProviderProfile) -> None:
    if provider.approval_status is ApprovalStatus.suspended:
        raise ForbiddenError("PROVIDER_SUSPENDED", "This provider account is suspended.")


async def _not_suspended(user: ProviderUser) -> User:
    _refuse_suspended(_business(user))
    return user


ActiveProvider = Annotated[User, Depends(_not_suspended)]


async def _balance(
    session: AsyncSession, payments: PaymentsContext, provider_id: uuid.UUID
) -> BalanceOut:
    days = (await load_settings(session)).payout_wait_days
    return await payments_api.balance(session, payments, provider_id, days)


@earnings_router.get("/balance", response_model=BalanceOut)
async def get_balance(user: ProviderUser, session: SessionDep, payments: PaymentsDep) -> BalanceOut:
    """What the provider earned with bookings that were paid online, and where it stands."""
    return await _balance(session, payments, _business(user).id)


@earnings_router.get("/earnings", response_model=Page[ProviderEarningOut])
async def list_provider_earnings(
    user: ProviderUser,
    session: SessionDep,
    payments: PaymentsDep,
    page: PageParamsDep,
    state: EarningState | None = None,
) -> Page[ProviderEarningOut]:
    """Closed bookings that brought money, the latest first. One that was cancelled for free
    isn't here."""
    rows = await payments_api.list_earnings(
        session, payments, _business(user).id, state, page.limit, id_from_cursor(page.cursor)
    )
    items, cursor = split_page(rows, page.limit)
    stmt = (
        select(Booking)
        .where(Booking.id.in_([row.reference_id for row in items]))
        .options(selectinload(Booking.tour))
    )
    bookings = {booking.id: booking for booking in (await session.execute(stmt)).scalars()}
    return Page[ProviderEarningOut](
        items=[ProviderEarningOut.build(row, bookings[row.reference_id]) for row in items],
        page=PageInfo(limit=page.limit, next_cursor=cursor),
    )


class PayoutDetailsSave(PayoutDetailsIn):
    password: Annotated[str, Field(max_length=128, description="The provider's own.")]


async def _limit_details(user: ProviderUser, limiter: RateLimiterDep, request: Request) -> None:
    await limiter.hit(rate_policies.PAYOUT_DETAILS, str(user.id), request=request)


@earnings_router.put(
    "/payout-details",
    responses=documents(
        "PROVIDER_SUSPENDED",
        "PAYOUT_DETAILS_UNAVAILABLE",
        "PASSWORD_NOT_SET",
        "WRONG_PASSWORD",
        "RATE_LIMITED",
    ),
    response_model=BalanceOut,
    dependencies=[Depends(_limit_details)],
)
async def save_payout_details(
    body: PayoutDetailsSave, user: ActiveProvider, session: SessionDep, payments: PaymentsDep
) -> BalanceOut:
    """The bank account for payouts, with the password sent again. After a change nothing is paid
    out for 3 days, and the provider gets an email. Only the last 4 characters can be read
    again."""
    await confirm_password(session, user, body.password)
    provider = await ProviderService(session).get(_business(user).id, for_update=True)
    _refuse_suspended(provider)  # again, now that nobody can change it
    await payments_api.save_details(session, payments, provider.id, body.account(), user.id)
    return await _balance(session, payments, provider.id)


@earnings_admin_router.get("/balance", response_model=BalanceOut)
async def get_balance_of_provider(
    provider_id: uuid.UUID, _: AdminUser, session: SessionDep, payments: PaymentsDep
) -> BalanceOut:
    provider = await ProviderService(session).get(provider_id)
    return await _balance(session, payments, provider.id)


@earnings_admin_router.post(
    "/payout-details/reveal",
    responses=documents("PAYOUT_DETAILS_UNAVAILABLE", "PAYOUT_ACCOUNT_NOT_READY"),
    response_model=BankAccountOut,
)
async def reveal_payout_details(
    provider_id: uuid.UUID, admin: AdminUser, session: SessionDep, payments: PaymentsDep
) -> BankAccountOut:
    """The whole bank account, to send a payout. With real money not in the first 3 days after a
    change. Every look is in the audit log."""
    provider = await ProviderService(session).get(provider_id)
    account = await payments_api.reveal_details(session, payments, provider.id, admin.id)
    return BankAccountOut.model_validate(account)
