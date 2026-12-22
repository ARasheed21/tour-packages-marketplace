import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Self

from pydantic import Field, StringConstraints

from app.contracts.payments import (
    Attention,
    PaymentMode,
    PaymentState,
    RefundReason,
    RefundStatus,
)
from app.core.schemas import RequestModel, ResponseModel
from app.modules.payments.models import ExchangeRate, Payment, PaymentAttempt, PaymentRefund
from app.modules.payments.refunds import left_of

CENTS = Decimal("0.01")
Amount = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]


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


class RefundRequest(RequestModel):
    """Give back more than the policy says."""

    amount: Amount = Field(description="In the payment's currency, at most what is `left`.")
    left: Amount = Field(
        description="What the page showed as `left`. After any other refund it is different, and "
        "the answer is 409 REFUND_LEFT_CHANGED: a double click can't refund twice."
    )
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ] = Field(description="Only admins can read it.")


class AdminRefundOut(ResponseModel):
    id: uuid.UUID
    amount: Decimal
    reason: RefundReason
    status: RefundStatus = Field(
        description="due (not sent yet, or refused and tried again), sending, done, "
        "needs_attention (an admin decides) or closed (returned another way)."
    )
    note: str | None
    tries: int
    problem: str | None = Field(description="How the last try ended, when it didn't work.")
    next_try_at: dt.datetime | None
    transaction_id: str = Field(description="The payment that is refunded.")
    gateway_refund_id: str | None
    created_at: dt.datetime
    done_at: dt.datetime | None

    @classmethod
    def build(cls, refund: PaymentRefund) -> Self:
        waits = refund.status in (RefundStatus.due, RefundStatus.sending)
        return cls(
            id=refund.id,
            amount=refund.amount_minor * CENTS,
            reason=RefundReason(refund.reason),
            status=RefundStatus(refund.status),
            note=refund.note,
            tries=refund.tries,
            problem=refund.problem,
            next_try_at=refund.next_try_at if waits else None,
            transaction_id=refund.transaction_id,
            gateway_refund_id=refund.gateway_refund_id,
            created_at=refund.created_at,
            done_at=refund.done_at,
        )


class AdminPaymentRow(ResponseModel):
    """A payment in the list."""

    id: uuid.UUID
    reference_type: str
    reference_id: uuid.UUID
    name: str = Field(description="What it is for.")
    state: PaymentState
    mode: PaymentMode
    amount: Decimal
    currency: str
    created_at: dt.datetime
    paid_at: dt.datetime | None
    needs_attention: Attention | None
    refunded: Decimal = Field(description="What went back, a second payment included.")
    refunding: Decimal = Field(description="What still has to go back.")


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
    refunds: list[AdminRefundOut] = Field(default_factory=list, description="Newest first.")
    left: Decimal = Field(description="How much can still be refunded.")

    @classmethod
    def build(
        cls, payment: Payment, attempts: list[PaymentAttempt], refunds: list[PaymentRefund]
    ) -> Self:
        return cls(
            id=payment.id,
            state=PaymentState(payment.state),
            mode=PaymentMode(payment.mode),
            price=payment.price_minor * CENTS,
            price_currency=payment.price_currency,
            amount=payment.amount_minor * CENTS,
            currency=payment.currency,
            rate=payment.rate,
            rate_day=payment.rate_day,
            commission_percent=payment.commission_percent,
            paid_at=payment.paid_at,
            needs_attention=Attention(payment.needs_attention) if payment.needs_attention else None,
            attempts=[PaymentAttemptOut.model_validate(a) for a in attempts],
            refunds=[AdminRefundOut.build(r) for r in reversed(refunds)],
            left=left_of(payment, refunds) * CENTS,
        )
