"""Starting a payment, and applying what the gateway says about it.

Two rules hold everywhere: the gateway is never called while a row is locked, and locks are taken
in the host's order first (PayableSource.lock), then the payment, then its attempt."""

import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.contracts.payments import (
    Money,
    Payable,
    PaymentMode,
    PaymentState,
    PaymentView,
    RefundReason,
    RefundStatus,
    RefundView,
)
from app.core.errors import ConflictError, UnauthenticatedError, UnprocessableError
from app.core.jobs import item_failed
from app.modules.payments.context import CREATING_FOR, LINK_REUSE, PaymentsContext
from app.modules.payments.ledger import refunds_of, update_ledger
from app.modules.payments.models import (
    AttemptStatus,
    ExchangeRate,
    Payment,
    PaymentAttempt,
    PaymentCallback,
)
from app.modules.payments.ports import (
    BadSignature,
    CheckoutRequest,
    GatewayRefused,
    GatewayTransaction,
    GatewayUnavailable,
)
from app.modules.payments.rates import convert, current, rate_for, unavailable
from app.modules.payments.refunds import money_of, return_unneeded

log = structlog.get_logger()

A = AttemptStatus
ASK_AT_MOST = 5  # attempts of one payment, newest first


def _not_due() -> ConflictError:
    return ConflictError("PAYMENT_NOT_DUE", "This isn't waiting for a payment.")


def _check(payable: Payable | None, now: datetime) -> Payable:
    if payable is None or not payable.open:
        raise _not_due()
    if payable.due_at is None or now >= payable.due_at:
        raise ConflictError("PAYMENT_DEADLINE_PASSED", "The time to pay is over.")
    if not payable.payer.phone:
        raise UnprocessableError(
            "PHONE_REQUIRED", "A phone number, with digits only, is needed to pay online."
        )
    return payable


async def payment_of(
    session: AsyncSession, reference_type: str, reference_id: uuid.UUID, *, lock: bool = False
) -> Payment | None:
    stmt = select(Payment).where(
        Payment.reference_type == reference_type, Payment.reference_id == reference_id
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return (await session.execute(stmt)).scalar_one_or_none()


async def _attempt_for_update(
    session: AsyncSession, attempt_id: uuid.UUID
) -> PaymentAttempt | None:
    return await session.get(
        PaymentAttempt, attempt_id, with_for_update=True, populate_existing=True
    )


async def _running(session: AsyncSession, payment: Payment) -> PaymentAttempt | None:
    stmt = (
        select(PaymentAttempt)
        .where(PaymentAttempt.payment_id == payment.id, PaymentAttempt.status.in_(A.RUNNING))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


def _finish(attempt: PaymentAttempt, status: str, now: datetime) -> None:
    attempt.status = status
    attempt.finished_at = now
    attempt.checkout_url = None  # it holds the page's secret, and nobody needs it any more


# --- starting ------------------------------------------------------------------------------


async def start(
    session: AsyncSession, ctx: PaymentsContext, payable: Payable, *, fresh: bool = False
) -> str:
    """The address of the gateway's page. Asking again gives the same one while it is new.

    fresh: the payer couldn't use the last link and wants another. Commits."""
    if not ctx.on:
        raise unavailable()
    _check(payable, ctx.clock())
    rate = await rate_for(session, ctx, payable.price.currency)
    asked = False
    while True:
        attempt = await _next_attempt(session, ctx, payable, rate, asked=asked)
        if attempt.status == A.creating:
            return await _create_page(session, ctx, payable, attempt)
        assert attempt.checkout_url is not None  # the database checks it
        old = ctx.clock() - attempt.created_at >= LINK_REUSE
        if asked or not (fresh or old):
            return attempt.checkout_url
        # Before the old link is given up: perhaps it was paid, and the message is late.
        asked = True
        settled = await ask(session, ctx, payable.reference_type, payable.reference_id, "start")
        if settled == "unknown":
            return attempt.checkout_url


async def _next_attempt(
    session: AsyncSession,
    ctx: PaymentsContext,
    payable: Payable,
    rate: ExchangeRate,
    *,
    asked: bool,
) -> PaymentAttempt:
    """The open attempt, or a new one in `creating` that the caller asks a page for. Commits."""
    assert ctx.mode is not None and ctx.gateway is not None
    now = ctx.clock()
    try:
        payable = _check(
            await ctx.payables.lock(session, payable.reference_type, payable.reference_id), now
        )
        payment = await payment_of(session, payable.reference_type, payable.reference_id, lock=True)
        if payment is None:
            payment = _new_payment(ctx.mode, payable, rate, ctx.charge_currency)
            session.add(payment)
            await session.flush()
        if payment.mode != ctx.mode:  # never real money for a test payment, or the reverse
            raise unavailable()
        if payment.state != PaymentState.unpaid:
            raise _not_due()
        running = await _running(session, payment)
        if running is not None:
            if running.status == A.creating:
                if now - running.created_at < CREATING_FOR:
                    raise _starting()
                _finish(running, A.closed, now)
            elif running.gateway != ctx.gateway.name or running.expires_at <= now or asked:
                _finish(running, A.closed, now)
            else:
                await session.commit()
                return running
            await session.flush()  # before the new one: only one may run
        assert payable.due_at is not None  # _check
        attempt = PaymentAttempt(
            payment_id=payment.id,
            gateway=ctx.gateway.name,
            mode=ctx.mode.value,
            status=A.creating,
            expires_at=payable.due_at,
        )
        session.add(attempt)
        await session.flush()
        await session.refresh(attempt)
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return attempt


def _starting() -> ConflictError:
    return ConflictError(
        "PAYMENT_STARTING", "The payment page is being prepared. Try again in a moment."
    )


def _new_payment(mode: PaymentMode, payable: Payable, rate: ExchangeRate, currency: str) -> Payment:
    return Payment(
        reference_type=payable.reference_type,
        reference_id=payable.reference_id,
        payer_id=payable.payer_id,
        payee_id=payable.payee_id,
        mode=mode.value,
        price_minor=payable.price.amount_minor,
        price_currency=payable.price.currency,
        rate=rate.rate,
        rate_day=rate.day,
        amount_minor=convert(payable.price.amount_minor, rate.rate),
        currency=currency,
        commission_percent=payable.commission_percent,
        state=PaymentState.unpaid.value,
    )


async def _create_page(
    session: AsyncSession, ctx: PaymentsContext, payable: Payable, attempt: PaymentAttempt
) -> str:
    """Ask the gateway for a page, with no row locked, and save what it says."""
    assert ctx.gateway is not None
    payment = await session.get_one(Payment, attempt.payment_id)
    attempt_id = attempt.id
    request = CheckoutRequest(
        reference=str(attempt_id),
        amount=Money(amount_minor=payment.amount_minor, currency=payment.currency),
        payer=payable.payer,
        description=payable.description,
        expires_in=max(60, int((attempt.expires_at - ctx.clock()).total_seconds())),
        callback_url=ctx.callback_url,
        return_url=ctx.return_url(payable),
    )
    await session.commit()
    try:
        checkout = await ctx.gateway.create_checkout(request)
    except (GatewayUnavailable, GatewayRefused) as exc:
        failed = await _attempt_for_update(session, attempt_id)
        if failed is not None and failed.status == A.creating:
            _finish(failed, A.closed, ctx.clock())
        await session.commit()
        ctx.count("start", "refused" if isinstance(exc, GatewayRefused) else "unavailable")
        if isinstance(exc, GatewayRefused):
            await ctx.alert(*_refused(exc.status))
        raise unavailable() from exc
    opened = await _attempt_for_update(session, attempt_id)
    assert opened is not None
    opened.gateway_order_id = checkout.order_id  # also when it was given up meanwhile
    if opened.status != A.creating:
        await session.commit()
        raise _starting()
    opened.status = A.open
    opened.checkout_url = checkout.url
    await session.commit()
    ctx.count("start", "opened")
    return checkout.url


def _refused(status: int) -> tuple[str, str, str]:
    """Two kinds, so that one payer's odd details can't hide that nobody can pay."""
    if status in (401, 403):
        return (
            "payment_refused",
            "The payment company refuses our requests",
            f"Making a payment page was answered with {status}. Nobody can pay until this is "
            "fixed. Usually a key is wrong or belongs to the other mode (test or live).",
        )
    return (
        "payment_page_refused",
        "The payment company refused to make a payment page",
        f"It answered with {status}. If other people can pay, something about this one payer's "
        "details was refused. If nobody can, an integration ID is usually wrong or belongs to "
        "the other mode (test or live).",
    )


# --- applying a result ------------------------------------------------------------------------


@dataclass(frozen=True)
class Applied:
    outcome: str
    payment_id: uuid.UUID | None = None
    alert: tuple[str, str, str] | None = None  # sent once the change is committed


async def apply(session: AsyncSession, ctx: PaymentsContext, found: GatewayTransaction) -> Applied:
    """What a transaction means for its payment. The only place that decides it, whether a
    signed message, the returning payer or the scheduled job brought it.

    The transaction is the gateway's own word: from a signed message or its answer to us. The
    payment is found by the gateway's order number, which is signed; nothing else in a message
    names it. A paid attempt never goes back to unpaid. The caller commits."""
    assert ctx.gateway is not None and ctx.mode is not None
    stmt = select(PaymentAttempt).where(
        PaymentAttempt.gateway == ctx.gateway.name,
        PaymentAttempt.mode == ctx.mode.value,
        PaymentAttempt.gateway_order_id == found.order_id,
    )
    attempt = (await session.execute(stmt)).scalar_one_or_none()
    if attempt is None:
        return Applied("unknown_order")
    payment = await session.get_one(Payment, attempt.payment_id)
    if found.child:  # a refund or a void: its amount and success are not a payment's
        return Applied("ignored", payment.id)
    if wrong := _mismatch(ctx, payment, found):
        return Applied(
            "mismatch",
            payment.id,
            (
                f"payment_mismatch_{payment.id}",
                "A payment message doesn't fit its payment",
                f"Payment {payment.id}: another {' and '.join(wrong)} than we asked for. It was "
                "saved and not applied. Look at the order in the payment company's dashboard.",
            ),
        )
    if found.pending:
        return Applied("pending", payment.id)
    payable = await ctx.payables.lock(session, payment.reference_type, payment.reference_id)
    fresh = await payment_of(session, payment.reference_type, payment.reference_id, lock=True)
    attempt = await session.get(
        PaymentAttempt, attempt.id, with_for_update=True, populate_existing=True
    )
    assert fresh is not None and attempt is not None  # neither is ever deleted
    return await _apply_locked(session, ctx, found, payable, fresh, attempt)


def _mismatch(ctx: PaymentsContext, payment: Payment, found: GatewayTransaction) -> list[str]:
    assert ctx.gateway is not None
    wrong = []
    if found.amount_minor != payment.amount_minor:
        wrong.append("amount")
    if found.currency != payment.currency:
        wrong.append("currency")
    if found.integration_id not in ctx.gateway.integrations:
        wrong.append("integration")
    if found.live is not None and found.live != (payment.mode == PaymentMode.live):
        wrong.append("mode")
    return wrong


async def _apply_locked(
    session: AsyncSession,
    ctx: PaymentsContext,
    found: GatewayTransaction,
    payable: Payable | None,
    payment: Payment,
    attempt: PaymentAttempt,
) -> Applied:
    now = ctx.clock()
    if not found.success or (found.reversed and attempt.status != A.paid):
        # Reversed before we ever saw it paid: the money is back with the payer.
        if attempt.status not in A.RUNNING:
            return Applied("ignored", payment.id)
        _finish(attempt, A.failed, now)
        return Applied("declined", payment.id)
    if attempt.status == A.paid and attempt.gateway_transaction_id == found.id:
        return Applied("known", payment.id)
    again = attempt.status == A.paid  # the same order was paid by a second transaction
    if again and found.reversed:  # that one went back already
        return Applied("ignored", payment.id)
    if not again:
        _finish(attempt, A.paid, now)
        attempt.gateway_transaction_id = found.id
    if again or payment.state == PaymentState.paid:
        new = await return_unneeded(session, ctx, payment, found, RefundReason.paid_twice)
        return Applied("paid_twice" if new else "known", payment.id)
    payment.state = PaymentState.paid.value
    payment.paid_at = now
    await _close_others(session, payment, attempt, now)
    await session.flush()
    await update_ledger(session, payment)
    if payable is None or not payable.open:
        await return_unneeded(session, ctx, payment, found, RefundReason.paid_late)
        return Applied("paid_late", payment.id)
    await ctx.payables.confirm(
        session, payable, Money(amount_minor=payment.amount_minor, currency=payment.currency)
    )
    return Applied("paid", payment.id)


async def _close_others(
    session: AsyncSession, payment: Payment, paid: PaymentAttempt, now: datetime
) -> None:
    other = await _running(session, payment)
    if other is not None and other.id != paid.id:
        _finish(other, A.closed, now)


async def handle_callback(
    session: AsyncSession, ctx: PaymentsContext, body: bytes, query: Mapping[str, str]
) -> str:
    """A message from the gateway. Saved and applied in one transaction, so that a message is
    either handled completely or can be handled again. Returns the outcome."""
    assert ctx.gateway is not None and ctx.mode is not None
    try:
        callback = ctx.gateway.read_callback(body, query)
    except BadSignature:
        ctx.count("callback", "bad_signature")
        log.warning("payment_callback_refused", gateway=ctx.gateway.name)
        raise UnauthenticatedError("INVALID_SIGNATURE", "The signature is wrong.") from None
    found = callback.transaction
    row_id = (
        await session.execute(
            insert(PaymentCallback)
            .values(
                id=uuid7(),
                gateway=ctx.gateway.name,
                signature=callback.signature,
                mode=ctx.mode.value,
                order_id=found.order_id[:64],
                transaction_id=found.id[:64],
                amount_minor=found.amount_minor,
                currency=found.currency[:8],
            )
            .on_conflict_do_nothing(constraint="uq_payment_callbacks_gateway_signature")
            .returning(PaymentCallback.id)
        )
    ).scalar_one_or_none()
    if row_id is None:
        await session.commit()
        ctx.count("callback", "duplicate")
        return "duplicate"
    applied = await apply(session, ctx, found)
    row = await session.get_one(PaymentCallback, row_id)
    row.outcome, row.payment_id = applied.outcome, applied.payment_id
    await session.commit()
    await _after(ctx, "callback", applied)
    return applied.outcome


async def _after(ctx: PaymentsContext, source: str, applied: Applied) -> None:
    ctx.count(source, applied.outcome)
    log.info(
        "payment_result",
        source=source,
        outcome=applied.outcome,
        payment_id=str(applied.payment_id) if applied.payment_id else None,
    )
    if applied.alert is not None:
        await ctx.alert(*applied.alert)


Settled = Literal["paid", "unpaid", "unknown"]


async def ask(
    session: AsyncSession,
    ctx: PaymentsContext,
    reference_type: str,
    reference_id: uuid.UUID,
    source: str,
) -> Settled:
    """Ask the gateway about every attempt that could have been paid, and apply its answers.

    `unknown`: it didn't answer, or a payment is still under way. Commits."""
    payment = await payment_of(session, reference_type, reference_id)
    if payment is None:
        await session.commit()
        return "unpaid"
    if payment.state == PaymentState.paid:
        await session.commit()
        return "paid"
    stmt = (
        select(PaymentAttempt.gateway_order_id)
        .where(
            PaymentAttempt.payment_id == payment.id,
            PaymentAttempt.gateway_order_id.is_not(None),
            PaymentAttempt.status != A.paid,
        )
        .order_by(PaymentAttempt.id.desc())
        .limit(ASK_AT_MOST)
    )
    orders = [order for order in (await session.execute(stmt)).scalars() if order is not None]
    await session.commit()  # nothing stays locked, or even open, while the gateway answers
    if not orders:
        return "unpaid"
    if ctx.gateway is None or ctx.mode != payment.mode:
        return "unknown"
    result: Settled = "unpaid"
    for order_id in orders:
        try:
            found = await ctx.gateway.find_by_order(order_id)
        except (GatewayUnavailable, GatewayRefused) as exc:
            log.warning("payment_ask_failed", source=source, error=type(exc).__name__)
            ctx.count(source, "unavailable")
            result = "unknown"
            continue
        if found is None:
            continue
        try:
            applied = await apply(session, ctx, found)
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        await _after(ctx, source, applied)
        if applied.outcome in ("paid", "paid_late", "paid_twice", "known"):
            return "paid"
        if applied.outcome in ("pending", "mismatch"):
            result = "unknown"
    return result


# A page that ended is asked about once more after this, when a payment on it has long arrived.
ENDED_FOR = timedelta(hours=1)
# And again in every run while there is no clear answer. After this a person has to look.
ASK_FOR = timedelta(days=7)
ENDED_BATCH = 100


async def ask_about_ended(
    sessions: async_sessionmaker[AsyncSession], ctx: PaymentsContext, *, seconds: float = 20.0
) -> int:
    """Ask the gateway one last time about every page that nobody can pay any more, whatever
    became of its booking. It finds the payment whose message never came: `apply` then returns
    the money if it isn't due. Returns how many payments it found. Safe to run twice at once."""
    if ctx.gateway is None or ctx.mode is None:
        return 0
    stop = time.monotonic() + seconds
    stmt = (
        select(PaymentAttempt.id, PaymentAttempt.gateway_order_id, PaymentAttempt.expires_at)
        .where(
            PaymentAttempt.last_asked_at.is_(None),
            PaymentAttempt.status != A.paid,
            PaymentAttempt.expires_at <= ctx.clock() - ENDED_FOR,
            PaymentAttempt.gateway_order_id.is_not(None),
            PaymentAttempt.gateway == ctx.gateway.name,
            PaymentAttempt.mode == ctx.mode.value,
        )
        # In another order every time: those without an answer never keep the rest waiting.
        .order_by(func.random())
        .limit(ENDED_BATCH)
    )
    async with sessions() as session:
        ended = (await session.execute(stmt)).all()
    count = 0
    for attempt_id, order_id, expires_at in ended:
        if time.monotonic() >= stop:
            break
        assert order_id is not None  # the query
        outcome = await _last_question(sessions, ctx, attempt_id, order_id)
        count += outcome in ("paid", "paid_late", "paid_twice")
        if outcome == "unclear" and ctx.clock() >= expires_at + ASK_FOR:
            await _asked(sessions, ctx, attempt_id)
            await ctx.alert(
                f"payment_unclear_{attempt_id}",
                "We can't find out whether a payment arrived",
                f"The payment company gave no clear answer about order {order_id} for "
                f"{ASK_FOR.days} days, and it isn't asked again. Look at the order in its "
                "dashboard.",
            )
    return count


async def _last_question(
    sessions: async_sessionmaker[AsyncSession],
    ctx: PaymentsContext,
    attempt_id: uuid.UUID,
    order_id: str,
) -> str:
    """What became of the page. `unclear`: ask again in the next run."""
    assert ctx.gateway is not None
    try:
        found = await ctx.gateway.find_by_order(order_id)
        if found is None:
            await _asked(sessions, ctx, attempt_id)
            return "nothing"
        async with sessions() as session, session.begin():
            applied = await apply(session, ctx, found)
        await _after(ctx, "job", applied)
        if applied.outcome == "pending":
            return "unclear"
        await _asked(sessions, ctx, attempt_id)
    except (GatewayUnavailable, GatewayRefused) as exc:
        log.warning("payment_ask_failed", source="job", error=type(exc).__name__)
        ctx.count("job", "unavailable")
        return "unclear"
    except Exception as exc:  # one page must not stop the others
        log.error("payment_ask_failed", attempt_id=str(attempt_id), exc_info=exc)
        item_failed()
        return "unclear"
    return applied.outcome


async def _asked(
    sessions: async_sessionmaker[AsyncSession], ctx: PaymentsContext, attempt_id: uuid.UUID
) -> None:
    async with sessions() as session, session.begin():
        await session.execute(
            update(PaymentAttempt)
            .where(PaymentAttempt.id == attempt_id)
            .values(last_asked_at=ctx.clock())
        )


# --- reading -----------------------------------------------------------------------------------


async def view(session: AsyncSession, ctx: PaymentsContext, payable: Payable) -> PaymentView | None:
    """None: payments are off, and nothing was ever paid for this. May commit."""
    payment = await payment_of(session, payable.reference_type, payable.reference_id)
    if payment is None:
        return await _estimate(session, ctx, payable)
    stmt = (
        select(PaymentAttempt.status)
        .where(PaymentAttempt.payment_id == payment.id)
        .order_by(PaymentAttempt.id.desc())
        .limit(1)
    )
    last = (await session.execute(stmt)).scalar_one_or_none()
    return PaymentView(
        state=PaymentState(payment.state),
        mode=PaymentMode(payment.mode),
        price=Money(amount_minor=payment.price_minor, currency=payment.price_currency),
        amount=Money(amount_minor=payment.amount_minor, currency=payment.currency),
        rate=f"{payment.rate.normalize():f}",
        rate_day=payment.rate_day.isoformat(),
        paid_at=payment.paid_at,
        refunds=[
            RefundView(
                amount=money_of(payment, r.amount_minor),
                reason=RefundReason(r.reason),
                status=RefundStatus(r.status),
                asked_at=r.created_at,
                done_at=r.done_at,
            )
            for r in await refunds_of(session, payment.id)
        ],
        waiting=last == A.open,
        declined=last == A.failed,
    )


async def _estimate(
    session: AsyncSession, ctx: PaymentsContext, payable: Payable
) -> PaymentView | None:
    if ctx.mode is None:
        return None
    # Only for somebody who can pay is it worth asking the rate service.
    good = await current(session, ctx, payable.price.currency) if payable.open else None
    return PaymentView(
        state=PaymentState.unpaid,
        mode=ctx.mode,
        price=payable.price,
        amount=Money(
            amount_minor=convert(payable.price.amount_minor, good.rate),
            currency=ctx.charge_currency,
        )
        if good
        else None,
        rate=f"{good.rate.normalize():f}" if good else None,
        rate_day=good.day.isoformat() if good else None,
        paid_at=None,
        refunds=[],
        waiting=False,
        declined=False,
    )


# The scheduled job waits this long after the deadline: a payment may be under way.
GRACE = timedelta(minutes=15)
# After this long without a clear answer the gateway is no longer waited for.
PATIENCE = timedelta(hours=24)
