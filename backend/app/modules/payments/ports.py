"""What the payments module needs from the host and from a payment gateway."""

import datetime as dt
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy import ColumnElement, Select, SQLColumnExpression
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.contracts.payments import Closing, Money, Payable, Payer, PaymentMode, RefundReason


class BadSignature(Exception):
    """The message is not from the gateway, or somebody changed it."""


class GatewayUnavailable(Exception):
    """No answer, or one that says nothing. Whatever was asked may have happened."""


class GatewayRefused(Exception):
    """A clear no, such as for a wrong key. Nothing happened."""

    def __init__(self, status: int) -> None:
        super().__init__(f"the gateway answered {status}")
        self.status = status


@dataclass(frozen=True)
class CheckoutRequest:
    reference: str  # unique for each attempt
    amount: Money
    payer: Payer
    description: str
    expires_in: int  # seconds
    callback_url: str  # for the gateway's signed messages
    return_url: str  # where the payer goes afterwards


@dataclass(frozen=True)
class Checkout:
    order_id: str
    url: str


@dataclass(frozen=True)
class GatewayTransaction:
    id: str
    order_id: str
    amount_minor: int
    currency: str
    integration_id: str
    success: bool
    pending: bool
    child: bool = False  # a refund or a void of another transaction, not a payment
    reversed: bool = False  # it was paid, and then refunded or voided
    live: bool | None = None  # none: the message doesn't say
    # How much of it went back in all. Not signed: only the gateway's answer to us counts.
    refunded_minor: int = 0
    # The gateway has passed the money on to us. None: it doesn't say.
    settled: bool | None = None


@dataclass(frozen=True)
class Callback:
    signature: str
    transaction: GatewayTransaction


class PaymentGateway(Protocol):
    name: str
    integrations: frozenset[str]  # the only ones whose messages count

    async def create_checkout(self, attempt: CheckoutRequest) -> Checkout: ...

    def read_callback(self, body: bytes, query: Mapping[str, str]) -> Callback: ...

    async def find_by_order(self, order_id: str) -> GatewayTransaction | None: ...

    async def get_transaction(self, transaction_id: str) -> GatewayTransaction: ...

    async def refund(self, transaction_id: str, amount_minor: int) -> GatewayTransaction: ...


class PayableSource(Protocol):
    """The host's side: what is paid for, and what happens once it is."""

    async def find(
        self, session: AsyncSession, reference_type: str, reference_id: UUID
    ) -> Payable | None: ...

    async def lock(
        self, session: AsyncSession, reference_type: str, reference_id: UUID
    ) -> Payable | None:
        """The same, read again under the host's own locks. The payment's lock comes after."""
        ...

    async def confirm(self, session: AsyncSession, payable: Payable, paid: Money) -> None:
        """It is paid: move it on, in this transaction. The caller commits."""
        ...

    async def refund_changed(
        self,
        session: AsyncSession,
        reference_type: str,
        reference_id: UUID,
        amount: Money,
        reason: RefundReason,
        *,
        done: bool,
    ) -> None:
        """Money is on its way back to the payer (not told for a cancellation, which says so
        itself), or it is there. In this transaction."""
        ...

    async def names(
        self, session: AsyncSession, reference_type: str, reference_ids: Sequence[UUID]
    ) -> Mapping[UUID, str]:
        """What an admin calls each of them."""
        ...

    async def closing(
        self, session: AsyncSession, reference_type: str, reference_id: UUID
    ) -> Closing | None:
        """How it ended. None while it can still take place, or if it never could."""
        ...

    def closed(
        self, reference_type: str, reference_id: SQLColumnExpression[UUID]
    ) -> ColumnElement[bool]:
        """Whether `closing` would answer for it, as part of a query about payments. Look up each
        id: a list of all that ever closed outgrows the memory of a query."""
        ...

    def on_hold(self, reference_type: str) -> Select[UUID]:
        """The ids of what somebody has to look at before its money is paid out."""
        ...

    async def frozen(self, session: AsyncSession, payee_id: UUID) -> bool:
        """Nothing is paid out to this payee for now."""
        ...

    async def payout_details_changed(
        self, session: AsyncSession, payee_id: UUID, last4: str, paused_until: dt.datetime
    ) -> None:
        """Tell them, in case it wasn't them. In this transaction."""
        ...


@dataclass(frozen=True)
class Payee:
    name: str
    frozen: bool  # nothing is paid out to them for now


@dataclass(frozen=True)
class Sold:
    """What a receipt says about something that was paid for. Never who paid it."""

    title: str
    day: dt.date | None
    outcome: str


@dataclass(frozen=True)
class PayoutNotice:
    payout_id: UUID
    payee_id: UUID
    number: str
    total: Money
    lines: int
    transfer_date: dt.date
    account_last4: str | None
    mode: PaymentMode


PayoutNews = Literal["issued", "cancelled", "unanswered", "problem", "solved"]


class PayeeSource(Protocol):
    """The host's side of payouts: who gets the money, and what for."""

    async def lock(self, session: AsyncSession, payee_id: UUID) -> bool:
        """Their row, before any lock of this module. False: there is no such payee."""
        ...

    async def find(
        self, session: AsyncSession, payee_ids: Sequence[UUID]
    ) -> Mapping[UUID, Payee]: ...

    async def sold(
        self, session: AsyncSession, reference_type: str, reference_ids: Sequence[UUID]
    ) -> Mapping[UUID, Sold]: ...

    async def told(
        self,
        session: AsyncSession,
        what: PayoutNews,
        notice: PayoutNotice,
        actor_id: UUID | None,
        note: str | None = None,
    ) -> None:
        """Something happened to a payout that was sent. In this transaction."""
        ...


@dataclass(frozen=True)
class RateQuote:
    rate: Decimal
    day: dt.date


class RateSource(Protocol):
    async def fetch(self, base: str, quote: str) -> RateQuote: ...


class PaymentMetrics(Protocol):
    def payment(self, source: str, outcome: str) -> None: ...


# (kind, subject, text). Kinds have their own cooldown. Never a key, a link or a person in it.
Alert = Callable[[str, str, str], Awaitable[None]]
AuditRecorder = Callable[[AsyncSession, AuditEntry], Awaitable[Any]]
