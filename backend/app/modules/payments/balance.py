"""What a payee has earned, and what of it can be paid out. Decided when it is read, so nothing
waits for a scheduled job."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, ColumnElement, ScalarSelect, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.contracts.payments import (
    EarningState,
    PaymentMode,
    PaymentState,
    PayoutStatus,
    RefundReason,
)
from app.modules.payments.context import PaymentsContext
from app.modules.payments.models import (
    Account,
    LedgerTransfer,
    Payment,
    PaymentEarning,
    PaymentRefund,
    Payout,
    PayoutLine,
)
from app.modules.payments.split import divide

E = EarningState
# A payout counts from the moment it was sent, whatever the payee says about it.
SENT = (PayoutStatus.issued.value, PayoutStatus.confirmed.value, PayoutStatus.problem.value)


@dataclass(frozen=True)
class Balance:
    mode: PaymentMode | None  # none: nobody has ever paid this payee, and payments are off
    currency: str
    upcoming_minor: int  # paid, and not over yet
    waiting_minor: int
    on_hold_minor: int
    ready_minor: int
    paid_out_minor: int
    next_ready_at: datetime | None  # when the next of the waiting ones is ready


@dataclass(frozen=True)
class Scope:
    where: list[ColumnElement[bool]]
    state: ColumnElement[str]


@dataclass(frozen=True)
class Earning:
    id: uuid.UUID
    reference_id: uuid.UUID
    state: EarningState
    paid_minor: int
    kept_minor: int
    commission_minor: int
    share_minor: int
    left_minor: int  # of the share, not paid out yet; below zero: too much was
    currency: str
    closed_at: datetime
    ready_at: datetime


async def mode_of(
    session: AsyncSession, ctx: PaymentsContext, payee_id: uuid.UUID
) -> PaymentMode | None:
    """The one that payments run in. While they are off, the one of the latest payment."""
    if ctx.mode is not None:
        return ctx.mode
    stmt = (
        select(Payment.mode)
        .where(Payment.payee_id == payee_id)
        .order_by(Payment.id.desc())
        .limit(1)
    )
    found = (await session.execute(stmt)).scalar_one_or_none()
    return PaymentMode(found) if found else None


def paid_so_far(column: InstrumentedAttribute[int]) -> ScalarSelect[int]:
    """The sum of a column of an earning's lines, in the payouts that were sent."""
    return (
        select(func.coalesce(func.sum(column), 0).cast(BigInteger))
        .join(Payout, Payout.id == PayoutLine.payout_id)
        .where(PayoutLine.earning_id == PaymentEarning.id, Payout.status.in_(SENT))
        .correlate(PaymentEarning)
        .scalar_subquery()
    )


# What is still owed for an earning. Below zero: too much was paid, because of a refund since.
LEFT = PaymentEarning.share_minor - paid_so_far(PayoutLine.share_minor)
WAS_PAID = (
    select(PayoutLine.id)
    .join(Payout, Payout.id == PayoutLine.payout_id)
    .where(PayoutLine.earning_id == PaymentEarning.id, Payout.status.in_(SENT))
    .correlate(PaymentEarning)
    .exists()
)


async def scope_of(
    session: AsyncSession,
    ctx: PaymentsContext,
    mode: PaymentMode,
    payee_id: uuid.UUID | None = None,
    *,
    frozen: bool = False,
) -> Scope:
    """Earnings of one payee, or of all, and the state that each is in. Join them to Payment."""
    where: list[ColumnElement[bool]] = [
        PaymentEarning.mode == mode.value,
        PaymentEarning.currency == ctx.charge_currency,
        PaymentEarning.limit_minor > 0,  # nothing was ever kept: not an earning
    ]
    kinds = select(Payment.reference_type).distinct()
    if payee_id is not None:
        where.append(PaymentEarning.payee_id == payee_id)
        kinds = kinds.where(Payment.payee_id == payee_id)
    states: list[tuple[ColumnElement[bool], str]] = [(WAS_PAID & (LEFT == 0), E.paid_out.value)]
    if frozen:
        return Scope(where, case(*states, else_=E.on_hold.value))
    held = [
        (Payment.reference_type == kind) & Payment.reference_id.in_(ctx.payables.on_hold(kind))
        for kind in (await session.execute(kinds)).scalars()
    ]
    states.append((LEFT < 0, E.ready.value))  # what somebody owes us waits for nothing
    if held:
        states.append((or_(*held), E.on_hold.value))
    states.append((PaymentEarning.ready_at <= ctx.clock(), E.ready.value))
    return Scope(where, case(*states, else_=E.waiting.value))


async def balance_of(session: AsyncSession, ctx: PaymentsContext, payee_id: uuid.UUID) -> Balance:
    mode = await mode_of(session, ctx, payee_id)
    sums: dict[str, tuple[int, datetime | None]] = {}
    upcoming = paid_out = 0
    if mode is not None:
        frozen = await ctx.payables.frozen(session, payee_id)
        scope = await scope_of(session, ctx, mode, payee_id, frozen=frozen)
        each = (
            select(scope.state.label("state"), LEFT.label("owed"), PaymentEarning.ready_at)
            .join(Payment, Payment.id == PaymentEarning.payment_id)
            .where(*scope.where)
            .subquery()
        )
        stmt = select(each.c.state, func.sum(each.c.owed), func.min(each.c.ready_at)).group_by(
            each.c.state
        )
        sums = {name: (int(sum_), first) for name, sum_, first in await session.execute(stmt)}
        upcoming = await _upcoming(session, ctx, payee_id, mode)
        L = LedgerTransfer
        sign = case((L.to_account == Account.paid_out, L.amount_minor), else_=-L.amount_minor)
        paid = select(func.coalesce(func.sum(sign), 0)).where(
            L.payee_id == payee_id,
            L.mode == mode.value,
            L.currency == ctx.charge_currency,
            or_(L.to_account == Account.paid_out, L.from_account == Account.paid_out),
        )
        paid_out = int((await session.execute(paid)).scalar_one())
    waiting = sums.get(E.waiting, (0, None))
    return Balance(
        mode=mode,
        currency=ctx.charge_currency,
        upcoming_minor=upcoming,
        waiting_minor=waiting[0],
        on_hold_minor=sums.get(E.on_hold, (0, None))[0],
        ready_minor=sums.get(E.ready, (0, None))[0],
        paid_out_minor=paid_out,
        next_ready_at=waiting[1],
    )


async def _upcoming(
    session: AsyncSession, ctx: PaymentsContext, payee_id: uuid.UUID, mode: PaymentMode
) -> int:
    """The payee's share of what is paid and not over, if it takes place."""
    P, R = Payment, PaymentRefund
    back = (
        select(func.coalesce(func.sum(R.amount_minor), 0))
        .where(R.payment_id == P.id, R.reason != RefundReason.paid_twice)
        .scalar_subquery()
    )
    stmt = select(P.amount_minor, back, P.commission_percent).where(
        P.payee_id == payee_id,
        P.mode == mode.value,
        P.currency == ctx.charge_currency,
        P.state == PaymentState.paid,
        ~select(PaymentEarning.id).where(PaymentEarning.payment_id == P.id).exists(),
        ~select(R.id).where(R.payment_id == P.id, R.reason == RefundReason.paid_late).exists(),
    )
    rows: Any = await session.execute(stmt)
    return sum(divide(max(0, paid - int(gone)), percent)[1] for paid, gone, percent in rows)


async def list_earnings(
    session: AsyncSession,
    ctx: PaymentsContext,
    payee_id: uuid.UUID,
    state: EarningState | None,
    limit: int,
    before_id: uuid.UUID | None,
) -> list[Earning]:
    """The latest first. Fetches limit + 1."""
    mode = await mode_of(session, ctx, payee_id)
    if mode is None:
        return []
    frozen = await ctx.payables.frozen(session, payee_id)
    scope = await scope_of(session, ctx, mode, payee_id, frozen=frozen)
    stmt = (
        select(PaymentEarning, Payment.reference_id, Payment.amount_minor, scope.state, LEFT)
        .join(Payment, Payment.id == PaymentEarning.payment_id)
        .where(*scope.where)
        .order_by(PaymentEarning.id.desc())
        .limit(limit + 1)
    )
    if state is not None:
        stmt = stmt.where(scope.state == state.value)
    if before_id is not None:
        stmt = stmt.where(PaymentEarning.id < before_id)
    return [
        Earning(
            id=earning.id,
            reference_id=reference_id,
            state=EarningState(found),
            paid_minor=paid,
            kept_minor=earning.kept_minor,
            commission_minor=earning.commission_minor,
            share_minor=earning.share_minor,
            left_minor=left,
            currency=earning.currency,
            closed_at=earning.closed_at,
            ready_at=earning.ready_at,
        )
        for earning, reference_id, paid, found, left in await session.execute(stmt)
    ]
