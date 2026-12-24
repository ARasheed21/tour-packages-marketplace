"""Whose money it is. Every movement is a row in ledger_transfers, and every balance the sum of
its rows, never a number somebody edits.

    gateway ──paid──> held ──closed──> payee and commission
       ^── refunded ──┘ ^── a refund after the closing takes it back ──┘
                                      payee ──a payout is sent──> paid_out

`update_ledger` compares a payment with its rows and adds what is missing. So it can run after
any change, twice as well as once, and `catch_up` can run it for whatever was forgotten: payments
from before the ledger, or ones that an older version of the API handled during a deploy.

Everything here needs the payment's lock. A second payment for the same thing (paid_twice) never
gets a row: it goes straight back and was never anybody's."""

import uuid
from collections.abc import Sequence
from datetime import timedelta

import structlog
from sqlalchemy import case, exists, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.contracts.payments import Closing, PaymentMode, PaymentState, RefundReason, RefundStatus
from app.core.jobs import item_failed
from app.modules.payments.context import PaymentsContext
from app.modules.payments.models import (
    Account,
    LedgerTransfer,
    Payment,
    PaymentEarning,
    PaymentRefund,
)
from app.modules.payments.split import divide, split

log = structlog.get_logger()

Sessions = async_sessionmaker[AsyncSession]
A = Account

# The payment company needs this long to send us the money, so nobody is paid out earlier with
# real payments, whatever the setting says.
_LIVE_WAIT_DAYS = 14
GONE = (RefundStatus.done.value, RefundStatus.closed.value)


def shortest_wait(mode: str | None) -> int:
    """In days, from the closing until a payout."""
    return _LIVE_WAIT_DAYS if mode == PaymentMode.live else 0


async def refunds_of(session: AsyncSession, payment_id: uuid.UUID) -> list[PaymentRefund]:
    stmt = (
        select(PaymentRefund)
        .where(PaymentRefund.payment_id == payment_id)
        .order_by(PaymentRefund.id)
        .execution_options(populate_existing=True)
    )
    return list((await session.execute(stmt)).scalars())


def given_back(refunds: Sequence[PaymentRefund]) -> int:
    """What went back of the payment itself, or is about to, also when our team returned it
    another way. A second payment isn't part of it."""
    return sum(r.amount_minor for r in refunds if r.reason != RefundReason.paid_twice)


async def earning_of(session: AsyncSession, payment_id: uuid.UUID) -> PaymentEarning | None:
    stmt = select(PaymentEarning).where(PaymentEarning.payment_id == payment_id)
    return (
        await session.execute(stmt.execution_options(populate_existing=True))
    ).scalar_one_or_none()


# --- writing -------------------------------------------------------------------------------


async def close(
    session: AsyncSession, reference_type: str, reference_id: uuid.UUID, closing: Closing
) -> None:
    """It is over: decide what is kept, whose it is, and when it can be paid out. In the caller's
    transaction. Again changes nothing: a correction keeps the first closing.

    Call it after `settle`, so that what goes back is known."""
    stmt = (
        select(Payment)
        .where(Payment.reference_type == reference_type, Payment.reference_id == reference_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    payment = (await session.execute(stmt)).scalar_one_or_none()
    if payment is not None:
        await close_payment(session, payment, closing)


async def close_payment(session: AsyncSession, payment: Payment, closing: Closing) -> None:
    """The caller holds the payment's lock."""
    if payment.state != PaymentState.paid:
        return
    late = any(
        r.reason == RefundReason.paid_late for r in await refunds_of(session, payment.id)
    )  # it had closed before it was paid: all of that goes back
    if not late and await earning_of(session, payment.id) is None:
        limit = payment.amount_minor
        if closing.penalty_minor is not None:
            limit = split(
                payment.amount_minor,
                payment.price_minor,
                closing.penalty_minor,
                payment.commission_percent,
            ).kept
        days = max(closing.wait_days, shortest_wait(payment.mode))
        session.add(
            PaymentEarning(
                payment_id=payment.id,
                payee_id=payment.payee_id,
                mode=payment.mode,
                currency=payment.currency,
                limit_minor=limit,
                closed_at=closing.at,
                ready_at=closing.at + timedelta(days=days),
            )
        )
        await session.flush()
    await update_ledger(session, payment)


async def update_ledger(session: AsyncSession, payment: Payment) -> None:
    """Add the transfers that this payment's own state asks for and that aren't there yet."""
    if payment.state != PaymentState.paid:
        return
    await session.flush()
    await session.execute(
        insert(LedgerTransfer)
        .values(
            id=uuid7(),
            **_transfer(payment, "paid", A.gateway, A.held, payment.amount_minor, "paid"),
        )
        .on_conflict_do_nothing(index_elements=["key"])
    )
    refunds = await refunds_of(session, payment.id)
    earning = await earning_of(session, payment.id)
    if earning is not None:  # before the refunds, which take from what is held
        _adjust(session, payment, earning, given_back(refunds))
        await session.flush()
    for refund in refunds:
        if (
            refund.status in GONE
            and not refund.in_ledger
            and refund.reason != RefundReason.paid_twice
        ):
            await _refunded(session, payment, refund)


def _transfer(
    payment: Payment, cause: str, source: Account, to: Account, amount: int, reason: str
) -> dict[str, object]:
    return {
        "key": f"{payment.id}:{cause}",
        "payment_id": payment.id,
        "payee_id": payment.payee_id,
        "mode": payment.mode,
        "from_account": source.value,
        "to_account": to.value,
        "amount_minor": amount,
        "currency": payment.currency,
        "reason": reason,
    }


def _adjust(session: AsyncSession, payment: Payment, earning: PaymentEarning, back: int) -> None:
    """Bring the shares to what is kept now. A refund takes from both, as if it had been known
    from the start."""
    kept = max(0, min(earning.limit_minor, payment.amount_minor - back))
    commission, share = divide(kept, payment.commission_percent)
    changes = (
        (A.payee, share - earning.share_minor),
        (A.commission, commission - earning.commission_minor),
    )
    if not any(change for _, change in changes):
        return
    earning.revision += 1
    earning.kept_minor, earning.commission_minor, earning.share_minor = kept, commission, share
    reason = "closed" if earning.revision == 1 else "corrected"
    for account, change in changes:
        if change:
            source, to = (A.held, account) if change > 0 else (account, A.held)
            cause = f"earning:{earning.revision}:{account.value}"
            session.add(
                LedgerTransfer(**_transfer(payment, cause, source, to, abs(change), reason))
            )


async def _refunded(session: AsyncSession, payment: Payment, refund: PaymentRefund) -> None:
    """The money went back through the gateway (done), or our team returned it another way
    (closed): then what is held for it is ours. Should a payer get both, the rest of the second
    one comes from there."""
    held = await _held(session, payment.id)
    first = min(refund.amount_minor, held)
    done = refund.status == RefundStatus.done
    to, reason = (A.gateway, "refunded") if done else (A.platform, "returned")
    moves = [(A.held, first)]
    if done:
        moves.append((A.platform, refund.amount_minor - first))
    for source, amount in moves:
        if amount > 0:
            cause = f"refund:{refund.id}:{source.value}"
            session.add(LedgerTransfer(**_transfer(payment, cause, source, to, amount, reason)))
    refund.in_ledger = True
    await session.flush()


async def _held(session: AsyncSession, payment_id: uuid.UUID) -> int:
    L = LedgerTransfer
    sign = case((L.to_account == A.held, L.amount_minor), else_=-L.amount_minor)
    stmt = select(func.coalesce(func.sum(sign), 0)).where(
        L.payment_id == payment_id, or_(L.to_account == A.held, L.from_account == A.held)
    )
    return int((await session.execute(stmt)).scalar_one())


# --- looking after it ------------------------------------------------------------------------

CATCH_UP_BATCH = 200


async def catch_up(sessions: Sessions, ctx: PaymentsContext) -> int:
    """Add what is missing: normally nothing. Each payment in a transaction of its own."""
    async with sessions() as session:
        found = await _behind(session, ctx)
    done = 0
    for payment_id in found:
        try:
            async with sessions() as session, session.begin():
                payment = await session.get_one(Payment, payment_id, with_for_update=True)
                closing = await ctx.payables.closing(
                    session, payment.reference_type, payment.reference_id
                )
                if closing is not None:
                    await close_payment(session, payment, closing)
                else:
                    await update_ledger(session, payment)
            done += 1
        except Exception as exc:
            log.error("ledger_catch_up_failed", payment_id=str(payment_id), exc_info=exc)
            item_failed()
    if done:
        log.info("ledger_caught_up", count=done)
    return done


async def _behind(session: AsyncSession, ctx: PaymentsContext) -> list[uuid.UUID]:
    P, R, L, E = Payment, PaymentRefund, LedgerTransfer, PaymentEarning
    late = exists().where(R.payment_id == P.id, R.reason == RefundReason.paid_late)
    types = (await session.execute(select(P.reference_type).distinct())).scalars().all()
    unclosed = [
        (P.reference_type == kind) & P.reference_id.in_(ctx.payables.closed(kind)) for kind in types
    ]
    if not unclosed:
        return []
    stmt = (
        select(P.id)
        .where(
            P.state == PaymentState.paid,
            or_(
                ~exists().where(L.payment_id == P.id),
                exists().where(
                    R.payment_id == P.id,
                    R.status.in_(GONE),
                    R.in_ledger.is_(False),
                    R.reason != RefundReason.paid_twice,
                ),
                or_(*unclosed) & ~late & ~exists().where(E.payment_id == P.id),
            ),
        )
        .order_by(P.id)
        .limit(CATCH_UP_BATCH)
    )
    return list((await session.execute(stmt)).scalars())


# What the ledger says about each payment, against what the payment, its refunds and its earning
# say: two ways to the same numbers.
_WRONG = text("""
SELECT p.id
FROM payments p
LEFT JOIN payment_earnings e ON e.payment_id = p.id
CROSS JOIN LATERAL (
    SELECT coalesce(sum(r.amount_minor), 0) AS gone
    FROM payment_refunds r
    WHERE r.payment_id = p.id AND r.reason <> 'paid_twice' AND r.status IN ('done', 'closed')
) r
CROSS JOIN LATERAL (
    SELECT
        coalesce(sum(CASE 'held' WHEN t.to_account THEN t.amount_minor
                                 WHEN t.from_account THEN -t.amount_minor END), 0) AS held,
        coalesce(sum(CASE 'commission' WHEN t.to_account THEN t.amount_minor
                                       WHEN t.from_account THEN -t.amount_minor END), 0)
            AS commission,
        coalesce(sum(CASE WHEN t.from_account = 'held' AND t.to_account = 'payee'
                              THEN t.amount_minor
                          WHEN t.from_account = 'payee' AND t.to_account = 'held'
                              THEN -t.amount_minor END), 0) AS share,
        coalesce(sum(CASE 'paid_out' WHEN t.to_account THEN t.amount_minor
                                     WHEN t.from_account THEN -t.amount_minor END), 0) AS paid_out
    FROM ledger_transfers t WHERE t.payment_id = p.id
) t
CROSS JOIN LATERAL (
    SELECT coalesce(sum(l.share_minor), 0) AS sent
    FROM payout_lines l JOIN payouts o ON o.id = l.payout_id
    WHERE l.payment_id = p.id AND o.status IN ('issued', 'confirmed', 'problem')
) o
WHERE p.state = 'paid' AND (
    t.held <> greatest(0, p.amount_minor - coalesce(e.kept_minor, 0) - r.gone)
    OR t.commission <> coalesce(e.commission_minor, 0)
    OR t.share <> coalesce(e.share_minor, 0)
    OR t.paid_out <> o.sent
)
ORDER BY p.id
LIMIT 100
""")


_WRONG_TOTAL = text("""
SELECT o.id FROM payouts o LEFT JOIN payout_lines l ON l.payout_id = o.id
GROUP BY o.id HAVING o.total_minor <> coalesce(sum(l.share_minor), 0)
ORDER BY o.id LIMIT 100
""")


async def check_ledger(sessions: Sessions, ctx: PaymentsContext) -> int:
    """Whether the money adds up and nothing is left behind, after `catch_up` had its chance. How
    many payments and payouts aren't right, with an alert."""
    async with sessions() as session:
        wrong = list((await session.execute(_WRONG)).scalars())
        totals = list((await session.execute(_WRONG_TOTAL)).scalars())
        # A payment without its closing still fits its own rows, so only this finds it.
        behind = await _behind(session, ctx)
    if wrong:
        log.error("ledger_mismatch", count=len(wrong), payment_ids=[str(i) for i in wrong[:20]])
        await ctx.alert(
            "ledger_mismatch",
            "The money of some payments doesn't add up",
            f"For {len(wrong)} {'payment' if len(wrong) == 1 else 'payments'} the recorded "
            "movements of money don't fit the payment, its refunds and its shares. Don't pay "
            f"these providers out before it is clear. First payments: "
            f"{', '.join(str(i) for i in wrong[:5])}.",
        )
    if behind:
        log.error("ledger_behind", count=len(behind), payment_ids=[str(i) for i in behind[:20]])
        await ctx.alert(
            "ledger_behind",
            "Some payments can't be settled",
            f"For {len(behind)} {'payment' if len(behind) == 1 else 'payments'} the shares or a "
            "refund could not be recorded, so what the provider sees is out of date and is "
            "not paid out. Search the log for ledger_catch_up_failed. First payments: "
            f"{', '.join(str(i) for i in behind[:5])}.",
        )
    if totals:
        log.error("payout_total_wrong", payout_ids=[str(i) for i in totals[:20]])
        await ctx.alert(
            "payout_total_wrong",
            "The total of a payout isn't the sum of its bookings",
            f"First payouts: {', '.join(str(i) for i in totals[:5])}.",
        )
    return len({*wrong, *behind}) + len(totals)
