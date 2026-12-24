import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.contracts.payments import PaymentState
from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.core.errors import NotFoundError
from app.core.pagination import AdminPage, AdminPageInfo, PageParamsDep, id_from_cursor, split_page
from app.modules.payments.admin import PaymentFilters, RefundFilter, full_view, list_payments
from app.modules.payments.context import PaymentsDep
from app.modules.payments.rates import PRICE_CURRENCY, confirm, held, latest, usable
from app.modules.payments.refunds import finish_by_hand, refund_by_admin, retry_refund
from app.modules.payments.schemas import (
    AdminPaymentOut,
    AdminPaymentRow,
    ExchangeRatesOut,
    RefundRequest,
)
from app.modules.payments.service import handle_callback

# Included on its own (app/main.py): the usual limits per address would stop the payment
# company's messages on a busy day.
callback_router = APIRouter(prefix="/payments/callbacks", tags=["payments"])
admin_router = APIRouter(prefix="/admin/exchange-rates", tags=["admin: payments"])


refunds_router = APIRouter(prefix="/admin/payments", tags=["admin: payments"])


@callback_router.post(
    "/paymob", responses=documents("INVALID_SIGNATURE", "NOT_FOUND", "PAYLOAD_TOO_LARGE")
)
async def paymob_callback(
    request: Request, session: SessionDep, payments: PaymentsDep
) -> dict[str, str]:
    """Paymob's messages about payments. Only one with Paymob's signature (`?hmac=`) counts, and
    each is handled once. 404 when payments are off."""
    if payments.gateway is None or payments.gateway.name != "paymob":
        raise NotFoundError()
    # Not the outcome: it is nobody else's business.
    await handle_callback(session, payments, await request.body(), request.query_params)
    return {"status": "ok"}


async def _rates(session: SessionDep, payments: PaymentsDep) -> ExchangeRatesOut:
    quote = payments.charge_currency
    current = await latest(session, PRICE_CURRENCY, quote)
    waiting = await held(session, PRICE_CURRENCY, quote)
    return ExchangeRatesOut.build(current, waiting, usable(current, payments.clock()))


@admin_router.get("", response_model=ExchangeRatesOut)
async def get_exchange_rates(
    _: AdminUser, session: SessionDep, payments: PaymentsDep
) -> ExchangeRatesOut:
    return await _rates(session, payments)


@admin_router.post("/{rate_id}/confirm", response_model=ExchangeRatesOut)
async def confirm_exchange_rate(
    rate_id: uuid.UUID, admin: AdminUser, session: SessionDep, payments: PaymentsDep
) -> ExchangeRatesOut:
    """Allow a rate that is more than 20% away from the one before."""
    await confirm(session, payments, rate_id, admin.id)
    return await _rates(session, payments)


# --- payments and refunds --------------------------------------------------------------------


@refunds_router.get("", response_model=AdminPage[AdminPaymentRow])
async def list_all_payments(
    _: AdminUser,
    session: SessionDep,
    payments: PaymentsDep,
    page: PageParamsDep,
    state: PaymentState | None = None,
    needs_attention: bool | None = None,
    refund: Annotated[
        RefundFilter | None, Query(description="Only payments with a refund that is like this.")
    ] = None,
) -> AdminPage[AdminPaymentRow]:
    """Every payment somebody has started, newest first."""
    filters = PaymentFilters(state=state, needs_attention=needs_attention, refund=refund)
    rows, total = await list_payments(
        session, payments, filters, page.limit, id_from_cursor(page.cursor)
    )
    items, cursor = split_page(rows, page.limit)
    return AdminPage[AdminPaymentRow](
        items=items, page=AdminPageInfo(limit=page.limit, next_cursor=cursor, total=total)
    )


@refunds_router.post(
    "/{payment_id}/refunds",
    responses=documents("NOTHING_TO_REFUND", "REFUND_LEFT_CHANGED", "REFUND_TOO_LARGE"),
    response_model=AdminPaymentOut,
)
async def refund_payment(
    payment_id: uuid.UUID,
    body: RefundRequest,
    admin: AdminUser,
    session: SessionDep,
    payments: PaymentsDep,
) -> AdminPaymentOut:
    """Give money back that the cancellation policy doesn't. It is sent within moments, and the
    traveler gets an email now and when it is done."""
    payment = await refund_by_admin(
        session,
        payments,
        payment_id,
        int(body.amount * 100),
        int(body.left * 100),
        body.reason,
        admin.id,
    )
    return await full_view(session, payment)


@refunds_router.post(
    "/refunds/{refund_id}/retry",
    responses=documents("REFUND_NOT_STUCK"),
    response_model=AdminPaymentOut,
)
async def retry_stuck_refund(
    refund_id: uuid.UUID, admin: AdminUser, session: SessionDep, payments: PaymentsDep
) -> AdminPaymentOut:
    """Try a refund again that needs attention. The payment company is asked first, so what went
    back meanwhile isn't sent again."""
    return await full_view(session, await retry_refund(session, payments, refund_id, admin.id))


@refunds_router.post(
    "/refunds/{refund_id}/finish",
    responses=documents("PAYMENT_UNAVAILABLE", "REFUND_NOT_STUCK", "REFUND_MAY_ARRIVE"),
    response_model=AdminPaymentOut,
)
async def finish_stuck_refund(
    refund_id: uuid.UUID, admin: AdminUser, session: SessionDep, payments: PaymentsDep
) -> AdminPaymentOut:
    """An admin dealt with a refund that needs attention. What the payment company says went back
    becomes its amount. If nothing did, it is closed as returned another way."""
    return await full_view(session, await finish_by_hand(session, payments, refund_id, admin.id))
