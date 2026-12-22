"""The only part of the payments module other modules may import."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.payments.admin import full_view
from app.modules.payments.context import PaymentsContext, PaymentsDep, get_payments
from app.modules.payments.rates import refresh_rate, unavailable
from app.modules.payments.refunds import refund_if_cancelled, settle
from app.modules.payments.schemas import AdminPaymentOut
from app.modules.payments.service import GRACE, PATIENCE, Settled, ask, payment_of, start, view

__all__ = [
    "PATIENCE",
    "GRACE",
    "AdminPaymentOut",
    "PaymentsContext",
    "PaymentsDep",
    "Settled",
    "admin_view",
    "ask",
    "get_payments",
    "refresh_rate",
    "refund_if_cancelled",
    "settle",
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
