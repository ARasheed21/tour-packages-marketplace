import datetime as dt
import uuid
from decimal import Decimal
from typing import Self

from pydantic import Field

from app.contracts.payments import Attention, PaymentMode, PaymentState
from app.core.schemas import ResponseModel
from app.modules.payments.models import ExchangeRate, Payment, PaymentAttempt


class ExchangeRateOut(ResponseModel):
    id: uuid.UUID
    base: str
    quote: str
    day: dt.date
    rate: Decimal


class ExchangeRatesOut(ResponseModel):
    current: ExchangeRateOut | None = Field(
        description="What payments start with. Null when there is none yet."
    )
    usable: bool = Field(description="False when the newest rate is too old: payments pause.")
    held: ExchangeRateOut | None = Field(
        description="A newer rate more than 20% away. It isn't used until an admin confirms it."
    )

    @classmethod
    def build(cls, current: ExchangeRate | None, held: ExchangeRate | None, ok: bool) -> Self:
        def out(rate: ExchangeRate | None) -> ExchangeRateOut | None:
            return ExchangeRateOut.model_validate(rate) if rate is not None else None

        return cls(current=out(current), usable=ok, held=out(held))


class PaymentAttemptOut(ResponseModel):
    """One try on the payment company's page. `gateway_order_id` finds it in its dashboard."""

    id: uuid.UUID
    gateway: str
    status: str
    gateway_order_id: str | None
    gateway_transaction_id: str | None
    created_at: dt.datetime
    finished_at: dt.datetime | None


class AdminPaymentOut(ResponseModel):
    """Never a link or a key."""

    id: uuid.UUID
    state: PaymentState
    mode: PaymentMode
    price: Decimal
    price_currency: str
    amount: Decimal
    currency: str
    rate: Decimal
    rate_day: dt.date
    commission_percent: int
    paid_at: dt.datetime | None
    needs_attention: Attention | None
    attempts: list[PaymentAttemptOut]

    @classmethod
    def build(cls, payment: Payment, attempts: list[PaymentAttempt]) -> Self:
        cents = Decimal("0.01")
        return cls(
            id=payment.id,
            state=PaymentState(payment.state),
            mode=PaymentMode(payment.mode),
            price=payment.price_minor * cents,
            price_currency=payment.price_currency,
            amount=payment.amount_minor * cents,
            currency=payment.currency,
            rate=payment.rate,
            rate_day=payment.rate_day,
            commission_percent=payment.commission_percent,
            paid_at=payment.paid_at,
            needs_attention=Attention(payment.needs_attention) if payment.needs_attention else None,
            attempts=[PaymentAttemptOut.model_validate(a) for a in attempts],
        )
