"""The only part of the payments module other modules may import."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.payments.context import PaymentsContext, PaymentsDep, get_payments
from app.modules.payments.models import PaymentAttempt
from app.modules.payments.rates import refresh_rate, unavailable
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
    "start",
    "unavailable",
    "view",
]


async def admin_view(
    session: AsyncSession, reference_type: str, reference_id: uuid.UUID
) -> AdminPaymentOut | None:
    """None: nobody has tried to pay."""
    payment = await payment_of(session, reference_type, reference_id)
    if payment is None:
        return None
    stmt = (
        select(PaymentAttempt)
        .where(PaymentAttempt.payment_id == payment.id)
        .order_by(PaymentAttempt.id.desc())
        .limit(20)
    )
    return AdminPaymentOut.build(payment, list((await session.execute(stmt)).scalars()))
