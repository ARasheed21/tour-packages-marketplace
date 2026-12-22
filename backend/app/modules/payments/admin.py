"""Payments as an admin sees them."""

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.payments import Attention, PaymentMode, PaymentState, RefundStatus
from app.core.db import count_rows
from app.modules.payments.context import PaymentsContext
from app.modules.payments.ledger import refunds_of
from app.modules.payments.models import Payment, PaymentAttempt, PaymentRefund
from app.modules.payments.refunds import OPEN
from app.modules.payments.schemas import CENTS, AdminPaymentOut, AdminPaymentRow


async def full_view(session: AsyncSession, payment: Payment) -> AdminPaymentOut:
    stmt = (
        select(PaymentAttempt)
        .where(PaymentAttempt.payment_id == payment.id)
        .order_by(PaymentAttempt.id.desc())
        .limit(20)
    )
    attempts = list((await session.execute(stmt)).scalars())
    return AdminPaymentOut.build(payment, attempts, await refunds_of(session, payment.id))


RefundFilter = Literal["on_its_way", "done"]
REFUND_FILTERS: dict[RefundFilter, tuple[RefundStatus, ...]] = {
    "on_its_way": (RefundStatus.due, RefundStatus.sending),
    "done": (RefundStatus.done,),
}


@dataclass(frozen=True)
class PaymentFilters:
    state: PaymentState | None = None
    needs_attention: bool | None = None
    refund: RefundFilter | None = None


def _filtered(filters: PaymentFilters) -> Select[Payment]:
    stmt = select(Payment)
    if filters.state is not None:
        stmt = stmt.where(Payment.state == filters.state.value)
    if filters.needs_attention is not None:
        flagged = Payment.needs_attention.is_not(None)
        stmt = stmt.where(flagged if filters.needs_attention else ~flagged)
    if filters.refund is not None:
        stmt = stmt.where(
            select(PaymentRefund.id)
            .where(
                PaymentRefund.payment_id == Payment.id,
                PaymentRefund.status.in_(REFUND_FILTERS[filters.refund]),
            )
            .exists()
        )
    return stmt


async def list_payments(
    session: AsyncSession,
    ctx: PaymentsContext,
    filters: PaymentFilters,
    limit: int,
    before_id: uuid.UUID | None,
) -> tuple[list[AdminPaymentRow], int]:
    """Newest first. Fetches limit + 1."""
    stmt = _filtered(filters).order_by(Payment.id.desc()).limit(limit + 1)
    if before_id is not None:
        stmt = stmt.where(Payment.id < before_id)
    payments = list((await session.execute(stmt)).scalars())
    sums = (
        select(PaymentRefund.payment_id, PaymentRefund.status, func.sum(PaymentRefund.amount_minor))
        .where(PaymentRefund.payment_id.in_([p.id for p in payments]))
        .group_by(PaymentRefund.payment_id, PaymentRefund.status)
    )
    done: dict[uuid.UUID, int] = {}
    waiting: dict[uuid.UUID, int] = {}
    for payment_id, status, amount in (await session.execute(sums)).all():
        if status == RefundStatus.done:
            done[payment_id] = int(amount)
        elif status in OPEN:
            waiting[payment_id] = waiting.get(payment_id, 0) + int(amount)
    names: dict[uuid.UUID, str] = {}
    for kind in {p.reference_type for p in payments}:
        ids = [p.reference_id for p in payments if p.reference_type == kind]
        names |= await ctx.payables.names(session, kind, ids)
    rows = [
        AdminPaymentRow(
            id=p.id,
            reference_type=p.reference_type,
            reference_id=p.reference_id,
            name=names.get(p.reference_id, p.reference_type),
            state=PaymentState(p.state),
            mode=PaymentMode(p.mode),
            amount=p.amount_minor * CENTS,
            currency=p.currency,
            created_at=p.created_at,
            paid_at=p.paid_at,
            needs_attention=Attention(p.needs_attention) if p.needs_attention else None,
            refunded=done.get(p.id, 0) * CENTS,
            refunding=waiting.get(p.id, 0) * CENTS,
        )
        for p in payments
    ]
    return rows, await count_rows(session, _filtered(filters))
