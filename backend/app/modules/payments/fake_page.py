"""The fake gateway's page. Only included when the fake gateway is on, never when hosted."""

from html import escape
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse

from app.core.deps import SessionDep
from app.core.errors import NotFoundError
from app.modules.payments.context import PaymentsDep
from app.modules.payments.gateways.fake import FakeGateway, FakeOrder
from app.modules.payments.service import handle_callback

router = APIRouter(prefix="/payments/fake", include_in_schema=False)


def _order(payments: PaymentsDep, order_id: str) -> tuple[FakeGateway, FakeOrder]:
    gateway = payments.gateway
    if not isinstance(gateway, FakeGateway) or order_id not in gateway.orders:
        raise NotFoundError()
    return gateway, gateway.orders[order_id]


@router.get("/{order_id}")
async def page(order_id: str, payments: PaymentsDep) -> HTMLResponse:
    _, order = _order(payments, order_id)
    amount = order.request.amount
    links = {
        "pay": "Pay",
        "pay-silently": "Pay, but lose the message",
        "decline": "Decline",
        "leave": "Leave",
    }
    items = "".join(
        f'<li><a href="{escape(order_id)}/{path}">{text}</a></li>' for path, text in links.items()
    )
    return HTMLResponse(
        '<!doctype html><html lang="en"><head><title>Fake payment page</title></head><body>'
        f"<main><h1>Fake payment page</h1><p>{escape(order.request.description)}: "
        f"{amount.currency} {amount.amount_minor / 100:,.2f}</p><ul>{items}</ul></main>"
        "</body></html>"
    )


@router.get("/{order_id}/{action}")
async def decide(
    order_id: str,
    action: Literal["pay", "pay-silently", "decline", "leave"],
    session: SessionDep,
    payments: PaymentsDep,
) -> RedirectResponse:
    gateway, order = _order(payments, order_id)
    if action != "leave":
        transaction = gateway.decide(order_id, success=action != "decline")
        if action != "pay-silently":
            await handle_callback(session, payments, *gateway.message(transaction))
    return RedirectResponse(order.request.return_url, status_code=303)
