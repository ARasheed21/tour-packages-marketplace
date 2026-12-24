"""The only part of the payments module other modules may import."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.payments.admin import full_view
from app.modules.payments.balance import Earning, balance_of, list_earnings
from app.modules.payments.context import PaymentsContext, PaymentsDep, get_payments
from app.modules.payments.ledger import catch_up, check_ledger, close, shortest_wait
from app.modules.payments.models import Payout
from app.modules.payments.payout_details import (
    details_of,
    paused_until,
    reveal_details,
    save_details,
)
from app.modules.payments.payouts import (
    PayoutFilters,
    cancel,
    change_of,
    confirm,
    is_stale,
    issue,
    lines_of,
    list_payouts,
    list_ready,
    one,
    prepare,
    ready_lines,
    refresh,
    remind,
    report_problem,
    settlement,
    solve,
)
from app.modules.payments.ports import Payee, PayoutNews, PayoutNotice, Sold
from app.modules.payments.rates import refresh_rate, unavailable
from app.modules.payments.refunds import refund_if_cancelled, settle
from app.modules.payments.schemas import (
    AdminPaymentOut,
    AdminPayoutOut,
    BalanceOut,
    BankAccountOut,
    EarningOut,
    PayoutCancel,
    PayoutChangeOut,
    PayoutCreate,
    PayoutDetailsIn,
    PayoutIssue,
    PayoutNote,
    PayoutRow,
    ReadyLineOut,
    ReadyLinesOut,
    ReadyPayeeOut,
    ReadyPayeesOut,
    ReceiptOut,
    SettlementOut,
)
from app.modules.payments.service import (
    GRACE,
    PATIENCE,
    Settled,
    ask,
    ask_about_ended,
    payment_of,
    start,
    view,
)

__all__ = [
    "PATIENCE",
    "GRACE",
    "AdminPaymentOut",
    "AdminPayoutOut",
    "BalanceOut",
    "BankAccountOut",
    "Earning",
    "EarningOut",
    "Payee",
    "Payout",
    "PayoutCancel",
    "PayoutChangeOut",
    "PayoutCreate",
    "PayoutDetailsIn",
    "PayoutFilters",
    "PayoutIssue",
    "PayoutNews",
    "PayoutNote",
    "PayoutNotice",
    "PayoutRow",
    "PaymentsContext",
    "PaymentsDep",
    "ReadyLineOut",
    "ReadyLinesOut",
    "ReadyPayeeOut",
    "ReadyPayeesOut",
    "ReceiptOut",
    "Settled",
    "SettlementOut",
    "Sold",
    "admin_view",
    "ask",
    "ask_about_ended",
    "balance",
    "cancel",
    "catch_up",
    "change_of",
    "check_ledger",
    "close",
    "confirm",
    "get_payments",
    "is_stale",
    "issue",
    "lines_of",
    "list_earnings",
    "list_payouts",
    "list_ready",
    "one",
    "payment_of",
    "prepare",
    "ready_lines",
    "refresh",
    "refresh_rate",
    "refund_if_cancelled",
    "remind",
    "report_problem",
    "reveal_details",
    "save_details",
    "settle",
    "settlement",
    "shortest_wait",
    "solve",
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
