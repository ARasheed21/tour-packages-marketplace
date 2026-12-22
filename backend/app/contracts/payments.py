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


class PaymentView(BaseModel):
    """A payment as the payer sees it. Before the first attempt, amount and rate are today's."""

    state: PaymentState
    mode: PaymentMode
    price: Money
    amount: Money | None  # none: there is no usable exchange rate
    rate: str | None
    rate_day: str | None
    paid_at: datetime | None
    attention: Attention | None
    waiting: bool  # an attempt is open, so its result may still come
    declined: bool  # the latest attempt failed
