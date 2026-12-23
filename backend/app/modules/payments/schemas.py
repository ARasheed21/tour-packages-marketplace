import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Self

from pydantic import AfterValidator, Field, StringConstraints

from app.contracts.media import MediaView
from app.contracts.payments import (
    Attention,
    EarningState,
    PaymentMode,
    PaymentState,
    PayoutStatus,
    RefundReason,
    RefundStatus,
)
from app.core.schemas import RequestModel, ResponseModel
from app.modules.payments.balance import Balance, Earning
from app.modules.payments.models import (
    ExchangeRate,
    Payment,
    PaymentAttempt,
    PaymentRefund,
    Payout,
    PayoutDetails,
    PayoutLine,
)
from app.modules.payments.payouts import DraftChange, ReadyLine, ReadyPayee, Settlement
from app.modules.payments.refunds import left_of
from app.modules.payments.vault import BankAccount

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


# --- what a payee has earned ---------------------------------------------------------------


def _iban(value: str) -> str:
    """Without spaces, in capitals, and with the right check digits (ISO 13616): that finds
    every single wrong digit."""
    iban = "".join(value.split()).upper()
    shaped = 15 <= len(iban) <= 34 and iban.isascii() and iban.isalnum()
    if not shaped or not iban[:2].isalpha() or not iban[2:4].isdigit():
        raise ValueError("not an IBAN")
    if iban.startswith("EG") and len(iban) != 29:
        raise ValueError("an Egyptian IBAN has 29 characters")
    if int("".join(str(int(char, 36)) for char in iban[4:] + iban[:4])) % 97 != 1:
        raise ValueError("a character of the IBAN is wrong")
    return iban


BankText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class PayoutDetailsIn(RequestModel):
    account_holder: BankText = Field(description="As the bank knows it.")
    bank_name: BankText
    iban: Annotated[str, StringConstraints(max_length=60), AfterValidator(_iban)] = Field(
        description="Spaces don't matter.", examples=["EG380019000500000000263180002"]
    )

    def account(self) -> BankAccount:
        return BankAccount(self.account_holder, self.bank_name, self.iban)


class BankAccountOut(ResponseModel):
    """The whole account, for the admin who sends the money."""

    account_holder: str
    bank_name: str
    iban: str


class PayoutDetailsOut(ResponseModel):
    last4: str = Field(description="Of the IBAN. The rest is never shown again.")
    changed_at: dt.datetime
    paused_until: dt.datetime | None = Field(
        description="Nothing is paid out before this, because the account changed. Null: over."
    )


class BalanceOut(ResponseModel):
    """What a provider earned with bookings that were paid online, after the commission."""

    mode: PaymentMode | None = Field(
        description="`test`: no real money. Null when there never was an online payment."
    )
    currency: str
    upcoming: Decimal = Field(description="Paid bookings that aren't over yet.")
    waiting: Decimal = Field(description="Over, inside the wait before a payout.")
    on_hold: Decimal = Field(description="Our team has to look at something first.")
    ready: Decimal = Field(
        description="Can be paid out. Below zero when refunds took back more than what is ready."
    )
    paid_out: Decimal
    next_ready_at: dt.datetime | None = Field(description="When the next waiting one is ready.")
    wait_days: int = Field(description="From the closing of a booking until it is ready.")
    payout_details: PayoutDetailsOut | None
    can_save_details: bool = Field(description="False while the platform can't encrypt them.")

    @classmethod
    def build(
        cls,
        balance: Balance,
        wait_days: int,
        details: PayoutDetails | None,
        paused_until: dt.datetime | None,
        can_save: bool,
    ) -> Self:
        return cls(
            mode=balance.mode,
            currency=balance.currency,
            upcoming=balance.upcoming_minor * CENTS,
            waiting=balance.waiting_minor * CENTS,
            on_hold=balance.on_hold_minor * CENTS,
            ready=balance.ready_minor * CENTS,
            paid_out=balance.paid_out_minor * CENTS,
            next_ready_at=balance.next_ready_at,
            wait_days=wait_days,
            payout_details=PayoutDetailsOut(
                last4=details.last4, changed_at=details.changed_at, paused_until=paused_until
            )
            if details
            else None,
            can_save_details=can_save,
        )


class EarningOut(ResponseModel):
    """What one closed booking brought."""

    id: uuid.UUID
    state: EarningState
    paid: Decimal = Field(description="What the traveler paid.")
    kept: Decimal = Field(description="What of it didn't go back.")
    commission: Decimal
    share: Decimal = Field(description="The provider's part of what was kept.")
    left: Decimal = Field(
        description="What of the share isn't paid out yet. Below zero after a refund that came "
        "later than the payout: the next payout is smaller."
    )
    currency: str
    closed_at: dt.datetime
    ready_at: dt.datetime

    @staticmethod
    def values(earning: Earning) -> dict[str, object]:
        return {
            "id": earning.id,
            "state": earning.state,
            "paid": earning.paid_minor * CENTS,
            "kept": earning.kept_minor * CENTS,
            "commission": earning.commission_minor * CENTS,
            "share": earning.share_minor * CENTS,
            "left": earning.left_minor * CENTS,
            "currency": earning.currency,
            "closed_at": earning.closed_at,
            "ready_at": earning.ready_at,
        }


# --- payouts -------------------------------------------------------------------------------

Typed = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
MAX_CHOSEN = 200


class ReadyPayeeOut(ResponseModel):
    """A provider who can be paid now."""

    provider_id: uuid.UUID
    name: str
    total: Decimal = Field(
        description="Not above zero when refunds took more than what is ready: nothing to send yet."
    )
    bookings: int

    @classmethod
    def build(cls, payee: ReadyPayee) -> Self:
        return cls(
            provider_id=payee.payee_id,
            name=payee.name,
            total=payee.total_minor * CENTS,
            bookings=payee.lines,
        )


class ReadyPayeesOut(ResponseModel):
    currency: str
    items: list[ReadyPayeeOut]


class ReceiptLineOut(ResponseModel):
    """One booking of a payout. Never who booked it."""

    booking_id: uuid.UUID
    tour_title: str
    tour_date: dt.date | None
    outcome: str = Field(description="completed, no_show or cancelled.")
    correction: bool = Field(
        description="An earlier payout paid for this booking too, and this is the difference."
    )
    kept: Decimal
    commission: Decimal
    share: Decimal

    @classmethod
    def of(cls, line: PayoutLine) -> Self:
        return cls(
            booking_id=line.reference_id,
            tour_title=line.title,
            tour_date=line.day,
            outcome=line.outcome,
            correction=line.correction,
            kept=line.kept_minor * CENTS,
            commission=line.commission_minor * CENTS,
            share=line.share_minor * CENTS,
        )


class ReadyLineOut(ReceiptLineOut):
    earning_id: uuid.UUID = Field(description="What `POST /admin/payouts` takes.")

    @classmethod
    def build(cls, line: ReadyLine) -> Self:
        return cls(
            earning_id=line.earning_id,
            booking_id=line.reference_id,
            tour_title=line.sold.title,
            tour_date=line.sold.day,
            outcome=line.sold.outcome,
            correction=line.correction,
            kept=line.kept_minor * CENTS,
            commission=line.commission_minor * CENTS,
            share=line.share_minor * CENTS,
        )


class ReadyLinesOut(ResponseModel):
    provider_id: uuid.UUID
    name: str
    mode: PaymentMode | None
    currency: str
    items: list[ReadyLineOut] = Field(
        description="At most 200. The rest can be in the next payout. A line below zero is part "
        "of every payout."
    )
    payout_details: PayoutDetailsOut | None


class PayoutCreate(RequestModel):
    provider_id: uuid.UUID
    earning_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=MAX_CHOSEN)] | None = (
        Field(default=None, description="Leave out for everything that is ready.")
    )


class PayoutIssue(RequestModel):
    transfer_date: dt.date = Field(description="The day of the transfer, not in the future.")
    bank_reference: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    proof_id: uuid.UUID | None = Field(
        default=None,
        description="The bank's confirmation, uploaded as `payout_proof` or `payout_proof_image`.",
    )
    already_sent: bool = Field(
        default=False,
        description="After 409 PAYOUT_CHANGED, when the bank has the transfer already: the receipt "
        "says what was sent, and the next payout corrects the difference.",
    )


class PayoutCancel(RequestModel):
    reason: Typed | None = Field(
        default=None, description="Needed once there is a receipt. The provider reads it."
    )


class PayoutNote(RequestModel):
    note: Typed


class PayoutRow(ResponseModel):
    """A payout in a list."""

    id: uuid.UUID
    number: str | None = Field(description="Null while it is a draft.")
    status: PayoutStatus
    mode: PaymentMode
    total: Decimal
    currency: str
    bookings: int
    provider_name: str
    created_at: dt.datetime
    issued_at: dt.datetime | None
    transfer_date: dt.date | None
    stale: bool = Field(description="A draft that is older than a week.")

    @classmethod
    def build(cls, payout: Payout, bookings: int, stale: bool) -> Self:
        return cls(
            id=payout.id,
            number=payout.number,
            status=PayoutStatus(payout.status),
            mode=PaymentMode(payout.mode),
            total=payout.total_minor * CENTS,
            currency=payout.currency,
            bookings=bookings,
            provider_name=payout.payee_name,
            created_at=payout.created_at,
            issued_at=payout.issued_at,
            transfer_date=payout.transfer_date,
            stale=stale,
        )


class ReceiptOut(ResponseModel):
    """A payout as both sides see it: always from what was saved, never calculated again."""

    id: uuid.UUID
    number: str | None
    status: PayoutStatus
    mode: PaymentMode = Field(description="`test`: no real money.")
    currency: str
    total: Decimal
    payer_name: str
    provider_name: str
    account_last4: str | None
    issued_at: dt.datetime | None
    transfer_date: dt.date | None
    bank_reference: str | None
    lines: list[ReceiptLineOut]
    proof: MediaView | None = Field(description="Its links last 10 minutes.")
    answered_at: dt.datetime | None
    problem_note: str | None
    solved_at: dt.datetime | None
    solved_note: str | None
    cancelled_at: dt.datetime | None
    cancel_reason: str | None

    @staticmethod
    def values(
        payout: Payout, lines: list[PayoutLine], proof: MediaView | None
    ) -> dict[str, object]:
        same = (
            "id", "number", "status", "mode", "currency", "payer_name", "account_last4",
            "issued_at", "transfer_date", "bank_reference", "answered_at", "problem_note",
            "solved_at", "solved_note", "cancelled_at", "cancel_reason",
        )  # fmt: skip
        return {name: getattr(payout, name) for name in same} | {
            "total": payout.total_minor * CENTS,
            "provider_name": payout.payee_name,
            "lines": [ReceiptLineOut.of(line) for line in lines],
            "proof": proof,
        }


class PayoutChangeOut(ResponseModel):
    total_now: Decimal
    bookings: int = Field(description="How many of them changed, or aren't ready any more.")
    account: bool = Field(description="The provider has another bank account since.")

    @classmethod
    def build(cls, change: DraftChange) -> Self:
        return cls(
            total_now=change.total_minor * CENTS, bookings=change.lines, account=change.account
        )


class AdminPayoutOut(ReceiptOut):
    provider_id: uuid.UUID
    created_at: dt.datetime
    stale: bool
    change: PayoutChangeOut | None = Field(
        description="For a draft: what is different since it was prepared."
    )


class SettlementOut(ResponseModel):
    """What the payment company says about the payments behind a payout."""

    settled: int = Field(description="It has passed the money on to us.")
    not_settled: int
    unknown: int = Field(description="No answer, or it doesn't say.")

    @classmethod
    def build(cls, found: Settlement) -> Self:
        return cls(settled=found.settled, not_settled=found.not_settled, unknown=found.unknown)
