"""The only part of the payments module other modules may import."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.payments.admin import full_view
from app.modules.payments.balance import Earning, balance_of, list_earnings
from app.modules.payments.context import PaymentsContext, PaymentsDep, get_payments
from app.modules.payments.ledger import catch_up, check_ledger, close, shortest_wait
from app.modules.payments.payout_details import (
    details_of,
    paused_until,
    reveal_details,
    save_details,
)
from app.modules.payments.rates import refresh_rate, unavailable
from app.modules.payments.refunds import refund_if_cancelled, settle
from app.modules.payments.schemas import (
    AdminPaymentOut,
    BalanceOut,
    BankAccountOut,
    EarningOut,
    PayoutDetailsIn,
)
from app.modules.payments.service import GRACE, PATIENCE, Settled, ask, payment_of, start, view

__all__ = [
    "PATIENCE",
    "GRACE",
    "AdminPaymentOut",
    "BalanceOut",
    "BankAccountOut",
    "Earning",
    "EarningOut",
    "PayoutDetailsIn",
    "PaymentsContext",
    "PaymentsDep",
    "Settled",
    "admin_view",
    "ask",
    "balance",
    "catch_up",
    "check_ledger",
    "close",
    "get_payments",
    "list_earnings",
    "refresh_rate",
    "refund_if_cancelled",
    "reveal_details",
    "save_details",
    "settle",
    "shortest_wait",
    "start",
    "unavailable",
    "view",
]


async def admin_view(
    session: AsyncSession, reference_type: str, reference_id: uuid.UUID
) -> AdminPaymentOut | None:
    """None: nobody has tried to pay."""
    payment = await payment_of(session, reference_type, reference_id)
    return await full_view(session, payment) if payment is not None else None


async def balance(
    session: AsyncSession, ctx: PaymentsContext, payee_id: uuid.UUID, wait_days: int
) -> BalanceOut:
    wait_days = max(wait_days, shortest_wait(ctx.mode))
    details = await details_of(session, payee_id)
    paused = paused_until(details, ctx.clock()) if details else None
    return BalanceOut.build(
        await balance_of(session, ctx, payee_id), wait_days, details, paused, ctx.vault.usable
    )
