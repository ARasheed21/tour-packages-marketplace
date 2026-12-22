"""What a payee has earned, and what of it can be paid out. Decided when it is read, so nothing
waits for a scheduled job."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.payments import EarningState, PaymentMode, PaymentState, RefundReason
from app.modules.payments.context import PaymentsContext
from app.modules.payments.models import (
    Account,
    LedgerTransfer,
    Payment,
    PaymentEarning,
    PaymentRefund,
)
from app.modules.payments.split import divide

E = EarningState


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
class Earning:
    id: uuid.UUID
    reference_id: uuid.UUID
    state: EarningState
    paid_minor: int
    kept_minor: int
    commission_minor: int
    share_minor: int
    currency: str
    closed_at: datetime
    ready_at: datetime


@dataclass(frozen=True)
class _Scope:
    """Earnings of one payee, never of two modes together."""

    where: list[ColumnElement[bool]] = field(default_factory=list)
    state: ColumnElement[str] = field(default_factory=lambda: literal(""))


async def _mode(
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


async def _scope(
    session: AsyncSession, ctx: PaymentsContext, payee_id: uuid.UUID, mode: PaymentMode
) -> _Scope:
    where: list[ColumnElement[bool]] = [
        PaymentEarning.payee_id == payee_id,
        PaymentEarning.mode == mode.value,
        PaymentEarning.currency == ctx.charge_currency,
        PaymentEarning.limit_minor > 0,  # nothing was ever kept: not an earning
    ]
    ready = case((PaymentEarning.ready_at <= ctx.clock(), E.ready.value), else_=E.waiting.value)
    if await ctx.payables.frozen(session, payee_id):
        return _Scope(where, literal(E.on_hold.value))
    kinds = select(Payment.reference_type).where(Payment.payee_id == payee_id).distinct()
    held = [
        (Payment.reference_type == kind) & Payment.reference_id.in_(ctx.payables.on_hold(kind))
        for kind in (await session.execute(kinds)).scalars()
    ]
    return _Scope(where, case((or_(*held), E.on_hold.value), else_=ready) if held else ready)


async def balance_of(session: AsyncSession, ctx: PaymentsContext, payee_id: uuid.UUID) -> Balance:
    mode = await _mode(session, ctx, payee_id)
    sums: dict[str, tuple[int, datetime | None]] = {}
    upcoming = paid_out = 0
    if mode is not None:
        scope = await _scope(session, ctx, payee_id, mode)
        state = scope.state.label("state")
        stmt = (
            select(state, func.sum(PaymentEarning.share_minor), func.min(PaymentEarning.ready_at))
            .join(Payment, Payment.id == PaymentEarning.payment_id)
            .where(*scope.where)
            .group_by(state)
        )
        sums = {name: (int(sum_), first) for name, sum_, first in await session.execute(stmt)}
        upcoming = await _upcoming(session, ctx, payee_id, mode)
        paid = select(func.coalesce(func.sum(LedgerTransfer.amount_minor), 0)).where(
            LedgerTransfer.payee_id == payee_id,
            LedgerTransfer.mode == mode.value,
            LedgerTransfer.currency == ctx.charge_currency,
            LedgerTransfer.to_account == Account.paid_out,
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
    mode = await _mode(session, ctx, payee_id)
    if mode is None:
        return []
    scope = await _scope(session, ctx, payee_id, mode)
    stmt = (
        select(PaymentEarning, Payment.reference_id, Payment.amount_minor, scope.state)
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
            currency=earning.currency,
            closed_at=earning.closed_at,
            ready_at=earning.ready_at,
        )
        for earning, reference_id, paid, found in await session.execute(stmt)
    ]
