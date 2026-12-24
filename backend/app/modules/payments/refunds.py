"""Deciding on refunds. Each is saved in the transaction of its cause, and sent afterwards by the
worker (refund_step.py), so a crash between the two loses nothing.

The payment's lock guards how much is left: whoever adds a refund, or ends one, holds it."""

import uuid
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.contracts.payments import (
    Attention,
    Money,
    PaymentState,
    PaymentView,
    RefundReason,
    RefundStatus,
)
from app.core.clock import utc_now
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.modules.payments.context import PaymentsContext
from app.modules.payments.ledger import given_back, refunds_of, update_ledger
from app.modules.payments.models import AttemptStatus, Payment, PaymentAttempt, PaymentRefund
from app.modules.payments.ports import GatewayRefused, GatewayTransaction, GatewayUnavailable
from app.modules.payments.rates import unavailable
from app.modules.payments.split import split

R = RefundStatus
OPEN = (R.due, R.sending, R.needs_attention)
# Results of a try after which the refund may have happened (PaymentRefund.problem).
NO_ANSWER = "no_answer"
FAILED = "error"  # of our own, at any point


def left_of(payment: Payment, refunds: Sequence[PaymentRefund]) -> int:
    """How much an admin can still refund. What was closed as returned another way is still at the
    gateway, so that a wrong "closed" can be put right."""
    if payment.state != PaymentState.paid:
        return 0
    return max(0, payment.amount_minor - given_back([r for r in refunds if r.status != R.closed]))


async def _paid_attempt(session: AsyncSession, payment: Payment) -> PaymentAttempt:
    """The one that paid it. A later one was a second payment."""
    stmt = (
        select(PaymentAttempt)
        .where(PaymentAttempt.payment_id == payment.id, PaymentAttempt.status == AttemptStatus.paid)
        .order_by(PaymentAttempt.finished_at, PaymentAttempt.id)
        .limit(1)
    )
    return (await session.execute(stmt)).scalar_one()


async def _lock(session: AsyncSession, payment_id: uuid.UUID) -> Payment | None:
    return await session.get(Payment, payment_id, with_for_update=True, populate_existing=True)


def money_of(payment: Payment, amount_minor: int) -> Money:
    return Money(amount_minor=amount_minor, currency=payment.currency)


# --- what is owed back ---------------------------------------------------------------------


async def settle(
    session: AsyncSession,
    reference_type: str,
    reference_id: uuid.UUID,
    penalty_minor: int,
    *,
    actor_id: uuid.UUID | None,
) -> Money | None:
    """It was cancelled: what goes back, saved in the caller's transaction. None when nothing was
    paid or nothing goes back.

    penalty_minor is in the price's currency. What our team gave back before counts: in all, the
    payer gets what the rules say, or what they already have if that is more.
    Works while payments are switched off too: then it is sent once they are on again."""
    stmt = (
        select(Payment)
        .where(Payment.reference_type == reference_type, Payment.reference_id == reference_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    payment = (await session.execute(stmt)).scalar_one_or_none()
    if payment is None or payment.state != PaymentState.paid:
        return None
    owed = split(
        payment.amount_minor, payment.price_minor, penalty_minor, payment.commission_percent
    ).refund
    amount = owed - given_back(await refunds_of(session, payment.id))
    if amount <= 0:
        return None
    attempt = await _paid_attempt(session, payment)
    assert attempt.gateway_transaction_id is not None  # the database checks it
    _add(
        session,
        payment,
        attempt.gateway,
        attempt.gateway_transaction_id,
        amount,
        RefundReason.cancelled,
        requested_by=actor_id,
    )
    await session.flush()
    return money_of(payment, amount)


def refund_if_cancelled(view: PaymentView, penalty_minor: int) -> Money | None:
    """What `settle` would give back now, to show before somebody cancels."""
    if view.state is not PaymentState.paid or view.amount is None:
        return None
    paid = view.amount.amount_minor
    before = sum(
        r.amount.amount_minor for r in view.refunds if r.reason is not RefundReason.paid_twice
    )
    owed = split(paid, view.price.amount_minor, penalty_minor, 0).refund
    return Money(amount_minor=max(0, owed - before), currency=view.amount.currency)


def _add(
    session: AsyncSession,
    payment: Payment,
    gateway: str,
    transaction_id: str,
    amount: int,
    reason: RefundReason,
    *,
    requested_by: uuid.UUID | None = None,
    note: str | None = None,
) -> PaymentRefund:
    refund = PaymentRefund(
        payment_id=payment.id,
        gateway=gateway,
        transaction_id=transaction_id,
        amount_minor=amount,
        reason=reason.value,
        requested_by=requested_by,
        note=note,
        next_try_at=utc_now(),
    )
    session.add(refund)
    return refund


async def return_unneeded(
    session: AsyncSession,
    ctx: PaymentsContext,
    payment: Payment,
    found: GatewayTransaction,
    reason: RefundReason,
) -> bool:
    """A payment that came too late, or a second one: all of it goes back. The caller holds the
    payment's lock. False when that was decided before: the gateway may tell about it again."""
    assert ctx.gateway is not None
    known = select(PaymentRefund.id).where(
        PaymentRefund.gateway == ctx.gateway.name, PaymentRefund.transaction_id == found.id
    )
    if (await session.execute(known.limit(1))).first() is not None:
        return False
    _add(session, payment, ctx.gateway.name, found.id, found.amount_minor, reason)
    await session.flush()
    await ctx.payables.refund_changed(
        session,
        payment.reference_type,
        payment.reference_id,
        money_of(payment, found.amount_minor),
        reason,
        done=False,
    )
    return True


# --- admins --------------------------------------------------------------------------------


async def audit(
    session: AsyncSession,
    ctx: PaymentsContext,
    payment: Payment,
    refund: PaymentRefund,
    what: str,
    actor_id: uuid.UUID | None,
) -> None:
    """In the history of what was paid for, where an admin looks. Never the note."""
    await ctx.audit(
        session,
        AuditEntry(
            actor_id=actor_id,
            action=f"payment.{what}",
            entity_type=payment.reference_type,
            entity_id=payment.reference_id,
            metadata={
                "refund_amount": str(refund.amount_minor * Decimal("0.01")),
                "refund_currency": payment.currency,
                "refund_reason": refund.reason,
            },
        ),
    )


async def refund_by_admin(
    session: AsyncSession,
    ctx: PaymentsContext,
    payment_id: uuid.UUID,
    amount_minor: int,
    left_minor: int,
    note: str,
    admin_id: uuid.UUID,
) -> Payment:
    """left_minor is what the admin saw. It is different after any other refund, so a double click
    or a second admin can't send the same money twice. Commits."""
    payment = await _lock(session, payment_id)
    if payment is None:
        raise NotFoundError("Payment not found.")
    left = left_of(payment, await refunds_of(session, payment.id))
    if left == 0:
        raise ConflictError("NOTHING_TO_REFUND", "Nothing is left to refund.")
    if left != left_minor:
        raise ConflictError(
            "REFUND_LEFT_CHANGED",
            "Another refund was made meanwhile. Look at what is left before you refund more.",
            {"left": str(left * Decimal("0.01"))},
        )
    if amount_minor > left:
        raise UnprocessableError("REFUND_TOO_LARGE", "That is more than what is left.")
    attempt = await _paid_attempt(session, payment)
    assert attempt.gateway_transaction_id is not None
    refund = _add(
        session,
        payment,
        attempt.gateway,
        attempt.gateway_transaction_id,
        amount_minor,
        RefundReason.admin,
        requested_by=admin_id,
        note=note,
    )
    await session.flush()
    await update_ledger(session, payment)  # it takes from the provider's share, if there is one
    await audit(session, ctx, payment, refund, "refund_requested", admin_id)
    await ctx.payables.refund_changed(
        session,
        payment.reference_type,
        payment.reference_id,
        money_of(payment, amount_minor),
        RefundReason.admin,
        done=False,
    )
    await session.commit()
    ctx.wake()
    return payment


def _not_stuck() -> ConflictError:
    return ConflictError("REFUND_NOT_STUCK", "This refund doesn't need a decision any more.")


async def lock_refund(
    session: AsyncSession, refund_id: uuid.UUID
) -> tuple[Payment, PaymentRefund] | None:
    """The payment first, as everywhere."""
    refund = await session.get(PaymentRefund, refund_id)
    if refund is None:
        return None
    payment = await _lock(session, refund.payment_id)
    fresh = await session.get(
        PaymentRefund, refund_id, with_for_update=True, populate_existing=True
    )
    assert payment is not None and fresh is not None  # neither is ever deleted
    return payment, fresh


async def _stuck(session: AsyncSession, refund_id: uuid.UUID) -> tuple[Payment, PaymentRefund]:
    found = await lock_refund(session, refund_id)
    if found is None:
        raise NotFoundError("Refund not found.")
    if found[1].status != R.needs_attention:
        raise _not_stuck()
    return found


async def clear_attention(session: AsyncSession, payment: Payment) -> None:
    """Once nothing of the payment waits for a person. Call it after a refund has moved on."""
    await session.flush()
    if all(r.status != R.needs_attention for r in await refunds_of(session, payment.id)):
        payment.needs_attention = None


def _may_arrive_until(refund: PaymentRefund, ctx: PaymentsContext) -> datetime | None:
    """The last try got no answer, so the refund may be under way without showing yet. The worker
    set `next_try_at` to when that is clear."""
    if refund.problem in (NO_ANSWER, FAILED) and refund.next_try_at > ctx.clock():
        return refund.next_try_at
    return None


async def retry_refund(
    session: AsyncSession, ctx: PaymentsContext, refund_id: uuid.UUID, admin_id: uuid.UUID
) -> Payment:
    """Let the worker try again. It asks the gateway first what went back meanwhile, and not
    before a refund without an answer has had the time to show up there. Commits."""
    payment, refund = await _stuck(session, refund_id)
    refund.next_try_at = _may_arrive_until(refund, ctx) or ctx.clock()
    refund.status, refund.tries = R.due.value, 0
    await clear_attention(session, payment)
    await audit(session, ctx, payment, refund, "refund_retried", admin_id)
    await session.commit()
    ctx.wake()
    return payment


async def known_total(session: AsyncSession, refund: PaymentRefund) -> int:
    """What went back of the transaction as far as we know."""
    stmt = select(PaymentRefund.amount_minor).where(
        PaymentRefund.gateway == refund.gateway,
        PaymentRefund.transaction_id == refund.transaction_id,
        PaymentRefund.status == R.done,
    )
    return sum((await session.execute(stmt)).scalars())


async def finish_by_hand(
    session: AsyncSession, ctx: PaymentsContext, refund_id: uuid.UUID, admin_id: uuid.UUID
) -> Payment:
    """An admin dealt with it. What the gateway says went back since is what counts, whatever
    amount that is. If it is nothing, the money was returned another way. Commits."""
    _, refund = await _stuck(session, refund_id)
    if (until := _may_arrive_until(refund, ctx)) is not None:
        raise ConflictError(
            "REFUND_MAY_ARRIVE",
            "The last try got no answer, so the money may still be on its way.",
            {"until": until.isoformat()},
        )
    gateway, transaction_id = refund.gateway, refund.transaction_id
    await session.commit()  # nothing stays locked while the gateway answers
    if ctx.gateway is None or ctx.gateway.name != gateway:
        raise unavailable()
    try:
        found = await ctx.gateway.get_transaction(transaction_id)
    except (GatewayUnavailable, GatewayRefused) as exc:
        raise unavailable() from exc
    payment, refund = await _stuck(session, refund_id)
    more = found.refunded_minor - await known_total(session, refund)
    if more > 0:
        refund.amount_minor = more
        await complete(session, ctx, payment, refund, actor_id=admin_id)
    else:
        refund.status = R.closed.value
        await clear_attention(session, payment)
        await update_ledger(session, payment)
        await audit(session, ctx, payment, refund, "refund_closed", admin_id)
    await session.commit()
    ctx.wake()  # another refund of the same payment may have waited for this one
    return payment


async def complete(
    session: AsyncSession,
    ctx: PaymentsContext,
    payment: Payment,
    refund: PaymentRefund,
    *,
    actor_id: uuid.UUID | None = None,
) -> None:
    """The money went back. The caller holds both locks, and commits."""
    refund.status, refund.done_at, refund.problem = R.done.value, ctx.clock(), None
    await clear_attention(session, payment)
    await update_ledger(session, payment)
    await audit(session, ctx, payment, refund, "refunded", actor_id)
    await ctx.payables.refund_changed(
        session,
        payment.reference_type,
        payment.reference_id,
        money_of(payment, refund.amount_minor),
        RefundReason(refund.reason),
        done=True,
    )


def give_up(payment: Payment, refund: PaymentRefund, problem: str) -> None:
    refund.status, refund.problem = R.needs_attention.value, problem
    payment.needs_attention = Attention.refund_failed.value
