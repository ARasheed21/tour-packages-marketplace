"""What can be paid for, and what a payment is (payments design). Stdlib and pydantic only."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


class PaymentMode(StrEnum):
    test = "test"
    live = "live"


class PaymentState(StrEnum):
    unpaid = "unpaid"
    paid = "paid"


class Attention(StrEnum):
    """Why a person has to look at a payment."""

    paid_late = "paid_late"  # the money came after the booking had closed
    paid_twice = "paid_twice"  # a second attempt succeeded as well
    refund_failed = "refund_failed"  # money that has to go back doesn't


class RefundReason(StrEnum):
    cancelled = "cancelled"  # what was paid for doesn't take place
    paid_late = "paid_late"  # the money came after it had closed
    paid_twice = "paid_twice"  # a second payment for the same thing
    admin = "admin"  # our team gives back more than the rules say


class RefundStatus(StrEnum):
    due = "due"  # not sent yet, or refused and tried again later
    sending = "sending"  # sent, and the gateway hasn't confirmed it yet
    done = "done"
    needs_attention = "needs_attention"  # the system gave up: a person decides
    closed = "closed"  # not through the gateway: our team returned it another way


class EarningState(StrEnum):
    waiting = "waiting"  # the days between the closing and the payout aren't over
    on_hold = "on_hold"  # somebody has to look first
    ready = "ready"  # it can be paid out
    paid_out = "paid_out"  # all of it is in payouts that were sent


class PayoutStatus(StrEnum):
    draft = "draft"  # prepared: its earnings are reserved, and nothing was sent yet
    issued = "issued"  # sent, with a numbered receipt that is never edited
    confirmed = "confirmed"  # the payee says that it arrived
    problem = "problem"  # the payee says that something is wrong
    cancelled = "cancelled"  # it doesn't count: what it paid is owed again


class Money(BaseModel):
    """An amount in the currency's smallest unit (cents, piastres). Never a float."""

    model_config = ConfigDict(frozen=True)

    amount_minor: Annotated[int, Field(ge=0)]
    currency: Currency


class Payer(BaseModel):
    """What a gateway asks about the person who pays."""

    model_config = ConfigDict(frozen=True)

    name: str
    email: str
    phone: str | None


class Payable(BaseModel):
    """Something to pay for, who pays, and who is owed. What it is, only the host knows."""

    model_config = ConfigDict(frozen=True)

    reference_type: Annotated[str, StringConstraints(min_length=1, max_length=20)]
    reference_id: UUID
    payer_id: UUID
    payee_id: UUID
    price: Money
    description: str
    due_at: datetime | None  # the last moment to start paying
    commission_percent: Annotated[int, Field(ge=0, le=100)]
    payer: Payer
    open: bool  # it still waits for its payment


class Closing(BaseModel):
    """What was paid for is over, whichever way: from now on the money belongs to somebody."""

    model_config = ConfigDict(frozen=True)

    at: datetime
    penalty_minor: Annotated[int, Field(ge=0)] | None  # in the price's currency; none: all is kept
    wait_days: Annotated[int, Field(ge=0)]  # until the payee's share can be paid out


class RefundView(BaseModel):
    """Money on its way back to the payer, or there already."""

    model_config = ConfigDict(frozen=True)

    amount: Money
    reason: RefundReason
    status: RefundStatus
    asked_at: datetime
    done_at: datetime | None


class PaymentView(BaseModel):
    """A payment as the payer sees it. Before the first attempt, amount and rate are today's."""

    state: PaymentState
    mode: PaymentMode
    price: Money
    amount: Money | None  # none: there is no usable exchange rate
    rate: str | None
    rate_day: str | None
    paid_at: datetime | None
    refunds: list[RefundView]  # oldest first
    waiting: bool  # an attempt is open, so its result may still come
    declined: bool  # the latest attempt failed
