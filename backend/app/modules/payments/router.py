import uuid

from fastapi import APIRouter, Request

from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.core.errors import NotFoundError
from app.modules.payments.context import PaymentsDep
from app.modules.payments.rates import PRICE_CURRENCY, confirm, held, latest, usable
from app.modules.payments.schemas import ExchangeRatesOut
from app.modules.payments.service import handle_callback

# Included on its own (app/main.py): the usual limits per address would stop the payment
# company's messages on a busy day.
callback_router = APIRouter(prefix="/payments/callbacks", tags=["payments"])
admin_router = APIRouter(prefix="/admin/exchange-rates", tags=["admin: payments"])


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
