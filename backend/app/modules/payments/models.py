import datetime as dt
import uuid
from collections.abc import Iterable
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.payments import (
    Attention,
    PaymentMode,
    PaymentState,
    PayoutStatus,
    RefundReason,
    RefundStatus,
)
from app.core.db import Base, CreatedAtMixin, TimestampMixin, UUIDPkMixin


def _known(column: str, values: Iterable[str]) -> str:
    return f"{column} IN ({', '.join(f"'{value}'" for value in values)})"


class AttemptStatus:
    creating = "creating"  # the gateway is being asked for a page
    open = "open"  # the payer has a link
    paid = "paid"
    failed = "failed"  # declined, or the gateway gave no page
    closed = "closed"  # replaced by a newer attempt, or out of time

    ALL = (creating, open, paid, failed, closed)
    RUNNING = (creating, open)


class Payment(UUIDPkMixin, TimestampMixin, Base):
    """What one thing costs and whether it is paid. Made at the first attempt to pay.

    Who pays, who is owed and what for are plain ids: the module doesn't know the host's
    tables (boundary)."""

    __tablename__ = "payments"

    reference_type: Mapped[str] = mapped_column(String(20))
    reference_id: Mapped[uuid.UUID]
    payer_id: Mapped[uuid.UUID]
    payee_id: Mapped[uuid.UUID]
    mode: Mapped[str] = mapped_column(String(4))
    price_minor: Mapped[int] = mapped_column(BigInteger)
    price_currency: Mapped[str] = mapped_column(CHAR(3))
    # Fixed at the first attempt: every later amount of this payment is in `currency`.
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    rate_day: Mapped[dt.date]
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(CHAR(3))
    commission_percent: Mapped[int] = mapped_column(SmallInteger)
    state: Mapped[str] = mapped_column(
        String(20), default=PaymentState.unpaid.value, server_default=PaymentState.unpaid.value
    )
    paid_at: Mapped[dt.datetime | None]
    needs_attention: Mapped[str | None] = mapped_column(String(20))

    __table_args__ = (
        UniqueConstraint(
            "reference_type", "reference_id", name="uq_payments_reference_type_reference_id"
        ),
        CheckConstraint(_known("mode", PaymentMode), name="mode_known"),
        CheckConstraint(_known("state", PaymentState), name="state_known"),
        CheckConstraint("(state = 'unpaid') = (paid_at IS NULL)", name="paid_has_date"),
        CheckConstraint(_known("needs_attention", Attention), name="attention_known"),
        CheckConstraint("price_minor > 0 AND amount_minor > 0", name="amounts_positive"),
        CheckConstraint("rate > 0", name="rate_positive"),
        CheckConstraint("commission_percent BETWEEN 0 AND 100", name="commission_in_range"),
        Index(
            "ix_payments_needs_attention",
            "id",
            postgresql_where=text("needs_attention IS NOT NULL"),
        ),
    )


class PaymentAttempt(UUIDPkMixin, TimestampMixin, Base):
    """One try on the gateway's page."""

    __tablename__ = "payment_attempts"

    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id", ondelete="CASCADE"))
    gateway: Mapped[str] = mapped_column(String(20))
    mode: Mapped[str] = mapped_column(String(4))
    status: Mapped[str] = mapped_column(String(20), default=AttemptStatus.creating)
    gateway_order_id: Mapped[str | None] = mapped_column(String(64))
    gateway_transaction_id: Mapped[str | None] = mapped_column(String(64))
    # Holds the page's secret: never log it.
    checkout_url: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[dt.datetime]
    finished_at: Mapped[dt.datetime | None]
    # When the gateway was asked about it for the last time, once nobody could pay it any more.
    last_asked_at: Mapped[dt.datetime | None]

    __table_args__ = (
        UniqueConstraint(
            "gateway", "mode", "gateway_order_id", name="uq_payment_attempts_gateway_order"
        ),
        UniqueConstraint(
            "gateway",
            "mode",
            "gateway_transaction_id",
            name="uq_payment_attempts_gateway_transaction",
        ),
        CheckConstraint(_known("mode", PaymentMode), name="mode_known"),
        CheckConstraint(_known("status", AttemptStatus.ALL), name="status_known"),
        CheckConstraint(
            "status <> 'open' OR (gateway_order_id IS NOT NULL AND checkout_url IS NOT NULL)",
            name="open_has_link",
        ),
        CheckConstraint(
            "status <> 'paid' OR gateway_transaction_id IS NOT NULL", name="paid_has_transaction"
        ),
        Index("ix_payment_attempts_payment_id_id", "payment_id", "id"),
        Index(
            "uq_payment_attempts_running",
            "payment_id",
            unique=True,
            postgresql_where=text("status IN ('creating', 'open')"),
        ),
        Index(
            "ix_payment_attempts_to_ask",
            "expires_at",
            postgresql_where=text("last_asked_at IS NULL AND status <> 'paid'"),
        ),
    )


class PaymentRefund(UUIDPkMixin, TimestampMixin, Base):
    """Money that goes back, saved together with its cause and sent afterwards
    (refund_step.py).

    It names the gateway's transaction, not only the payment: what was paid twice has two."""

    __tablename__ = "payment_refunds"

    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id", ondelete="CASCADE"))
    gateway: Mapped[str] = mapped_column(String(20))
    transaction_id: Mapped[str] = mapped_column(String(64))
    amount_minor: Mapped[int] = mapped_column(BigInteger)  # in the payment's currency
    reason: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)  # an admin's words, only for admins
    requested_by: Mapped[uuid.UUID | None]  # none: the system
    status: Mapped[str] = mapped_column(
        String(20), default=RefundStatus.due.value, server_default=RefundStatus.due.value
    )
    tries: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")  # times sent
    next_try_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    # The refund's own transaction, once the gateway has answered.
    gateway_refund_id: Mapped[str | None] = mapped_column(String(64))
    problem: Mapped[str | None] = mapped_column(String(40))  # a code, for the last failed try
    done_at: Mapped[dt.datetime | None]
    # Its money has moved in the ledger too (ledger.py).
    in_ledger: Mapped[bool] = mapped_column(default=False, server_default=text("false"))

    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="amount_positive"),
        CheckConstraint(_known("reason", RefundReason), name="reason_known"),
        CheckConstraint(_known("status", RefundStatus), name="status_known"),
        CheckConstraint("(status = 'done') = (done_at IS NOT NULL)", name="done_has_date"),
        Index("ix_payment_refunds_payment_id_id", "payment_id", "id"),
        Index("ix_payment_refunds_transaction", "gateway", "transaction_id"),
        Index(
            "ix_payment_refunds_next_try_at",
            "next_try_at",
            postgresql_where=text("status IN ('due', 'sending')"),
        ),
        # Two refunds of one transaction at the same time couldn't be told apart.
        Index(
            "uq_payment_refunds_sending",
            "gateway",
            "transaction_id",
            unique=True,
            postgresql_where=text("status = 'sending'"),
        ),
    )


class Account(StrEnum):
    """Where money can be. Each transfer takes it from one and puts it into another."""

    gateway = "gateway"  # outside: the payer's side of the payment company
    held = "held"  # paid, and not yet anybody's: what is paid for may still be cancelled
    payee = "payee"  # owed to whoever is paid through us
    commission = "commission"
    platform = "platform"  # ours, because our team returned the same amount another way
    paid_out = "paid_out"


class LedgerTransfer(UUIDPkMixin, CreatedAtMixin, Base):
    """One movement of money. Rows are only ever added: a database trigger refuses the rest. What
    was wrong is put right by another transfer."""

    __tablename__ = "ledger_transfers"

    key: Mapped[str] = mapped_column(String(100), unique=True)  # one per cause, never twice
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id"))
    payee_id: Mapped[uuid.UUID]
    mode: Mapped[str] = mapped_column(String(4))
    from_account: Mapped[str] = mapped_column(String(20))
    to_account: Mapped[str] = mapped_column(String(20))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(CHAR(3))
    reason: Mapped[str] = mapped_column(String(20))

    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="amount_positive"),
        CheckConstraint("from_account <> to_account", name="accounts_differ"),
        CheckConstraint(_known("from_account", Account), name="from_known"),
        CheckConstraint(_known("to_account", Account), name="to_known"),
        CheckConstraint(_known("mode", PaymentMode), name="mode_known"),
        Index("ix_ledger_transfers_payment_id", "payment_id"),
        Index("ix_ledger_transfers_payee_id", "payee_id", "mode"),
    )


class PaymentEarning(UUIDPkMixin, TimestampMixin, Base):
    """What is kept of a payment once its booking (or whatever it was for) is over, and who gets
    it. Made with the closing, also when nothing is kept. A later refund lowers it."""

    __tablename__ = "payment_earnings"

    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id", ondelete="CASCADE"))
    payee_id: Mapped[uuid.UUID]
    mode: Mapped[str] = mapped_column(String(4))
    currency: Mapped[str] = mapped_column(CHAR(3))
    limit_minor: Mapped[int] = mapped_column(BigInteger)  # the most that the rules let us keep
    kept_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    commission_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    share_minor: Mapped[int] = mapped_column(BigInteger, default=0)  # the payee's
    revision: Mapped[int] = mapped_column(default=0)  # counts the changes, for the ledger's keys
    closed_at: Mapped[dt.datetime]
    # Fixed at the closing: a later change of the wait is for later closings.
    ready_at: Mapped[dt.datetime]

    __table_args__ = (
        UniqueConstraint("payment_id", name="uq_payment_earnings_payment_id"),
        CheckConstraint(_known("mode", PaymentMode), name="mode_known"),
        CheckConstraint("kept_minor BETWEEN 0 AND limit_minor", name="kept_in_range"),
        CheckConstraint(
            "commission_minor >= 0 AND share_minor >= 0"
            " AND commission_minor + share_minor = kept_minor",
            name="parts_add_up",
        ),
        CheckConstraint("ready_at >= closed_at", name="ready_after_closed"),
        Index("ix_payment_earnings_payee_id_id", "payee_id", "id"),
    )


class PayoutDetails(TimestampMixin, Base):
    """Where a payee's money goes. Only the last characters can be read without the key."""

    __tablename__ = "payout_details"

    payee_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    secret: Mapped[str] = mapped_column(Text)  # payout_details.py
    last4: Mapped[str] = mapped_column(String(4))
    changed_at: Mapped[dt.datetime]


class Payout(UUIDPkMixin, TimestampMixin, Base):
    """Money sent to a payee, and its receipt. Once it is issued, what it says about the money
    never changes: a wrong one is cancelled, and a new one gets another number."""

    __tablename__ = "payouts"

    payee_id: Mapped[uuid.UUID]
    mode: Mapped[str] = mapped_column(String(4))
    currency: Mapped[str] = mapped_column(CHAR(3))
    status: Mapped[str] = mapped_column(String(20), default=PayoutStatus.draft.value)
    total_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    number: Mapped[str | None] = mapped_column(String(30))  # none while it is a draft
    # As they were when it was prepared.
    payer_name: Mapped[str] = mapped_column(Text)
    payee_name: Mapped[str] = mapped_column(Text)
    account_last4: Mapped[str | None] = mapped_column(String(4))
    account_changed_at: Mapped[dt.datetime | None]  # tells whether it is another one since
    prepared_by: Mapped[uuid.UUID]
    issued_by: Mapped[uuid.UUID | None]
    issued_at: Mapped[dt.datetime | None]
    transfer_date: Mapped[dt.date | None]
    bank_reference: Mapped[str | None] = mapped_column(Text)
    proof_id: Mapped[uuid.UUID | None]  # the bank's confirmation, a file of the host
    # The payee's answer, and ours to a problem.
    answered_at: Mapped[dt.datetime | None]
    problem_note: Mapped[str | None] = mapped_column(Text)
    solved_at: Mapped[dt.datetime | None]
    solved_by: Mapped[uuid.UUID | None]
    solved_note: Mapped[str | None] = mapped_column(Text)
    reminded_at: Mapped[dt.datetime | None]
    cancelled_by: Mapped[uuid.UUID | None]
    cancelled_at: Mapped[dt.datetime | None]
    cancel_reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("number", name="uq_payouts_number"),
        CheckConstraint(_known("mode", PaymentMode), name="mode_known"),
        CheckConstraint(_known("status", PayoutStatus), name="status_known"),
        CheckConstraint("total_minor > 0", name="total_positive"),
        CheckConstraint(
            "(number IS NULL) = (issued_at IS NULL) AND (number IS NULL) = (transfer_date IS NULL)"
            " AND (number IS NULL) = (bank_reference IS NULL)",
            name="issued_together",
        ),
        CheckConstraint(
            "CASE status WHEN 'draft' THEN number IS NULL WHEN 'cancelled' THEN true"
            " ELSE number IS NOT NULL END",
            name="number_fits_status",
        ),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="cancelled_has_date"
        ),
        Index("ix_payouts_payee_id_id", "payee_id", "id"),
        Index("ix_payouts_status", "status"),
    )


class PayoutLine(UUIDPkMixin, CreatedAtMixin, Base):
    """What a payout pays for one earning, copied when it was prepared.

    What is still owed for an earning is its share minus its lines in the payouts that were sent.
    So a refund after a payout needs no row of its own: too much was paid, and the next payout
    gets a line below zero."""

    __tablename__ = "payout_lines"

    payout_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payouts.id", ondelete="CASCADE"))
    earning_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payment_earnings.id"))
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id"))
    # The first line of an earning, its second, and so on. Two payouts that are made from the same
    # numbers get the same one, and the database refuses the later.
    nth: Mapped[int] = mapped_column(SmallInteger)
    reference_type: Mapped[str] = mapped_column(String(20))
    reference_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(Text)
    day: Mapped[dt.date | None]
    outcome: Mapped[str] = mapped_column(String(20))
    correction: Mapped[bool]  # an earlier payout paid for it too
    kept_minor: Mapped[int] = mapped_column(BigInteger)
    commission_minor: Mapped[int] = mapped_column(BigInteger)
    share_minor: Mapped[int] = mapped_column(BigInteger)

    __table_args__ = (
        UniqueConstraint("payout_id", "earning_id", name="uq_payout_lines_payout_id_earning_id"),
        UniqueConstraint("earning_id", "nth", name="uq_payout_lines_earning_id_nth"),
        CheckConstraint("share_minor <> 0", name="share_not_zero"),
        CheckConstraint("correction OR share_minor > 0", name="only_corrections_below_zero"),
        CheckConstraint("commission_minor + share_minor = kept_minor", name="parts_add_up"),
        Index("ix_payout_lines_payment_id", "payment_id"),
    )


class PayoutCounter(Base):
    """The last number of each year. Its row stays locked until the receipt that took the number
    is saved, so there are no gaps."""

    __tablename__ = "payout_counters"

    mode: Mapped[str] = mapped_column(String(4), primary_key=True)
    year: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    last: Mapped[int]


class PaymentCallback(UUIDPkMixin, CreatedAtMixin, Base):
    """A signed message that was handled, so the same one is never handled twice. Only its
    numbers: the message itself has the payer's name, email and card digits."""

    __tablename__ = "payment_callbacks"

    gateway: Mapped[str] = mapped_column(String(20))
    signature: Mapped[str] = mapped_column(String(128))
    mode: Mapped[str] = mapped_column(String(4))
    order_id: Mapped[str] = mapped_column(String(64))
    transaction_id: Mapped[str] = mapped_column(String(64))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(8))
    outcome: Mapped[str | None] = mapped_column(String(20))
    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("payments.id", ondelete="CASCADE"), index=True
    )

    __table_args__ = (
        UniqueConstraint("gateway", "signature", name="uq_payment_callbacks_gateway_signature"),
    )


class RateStatus:
    active = "active"
    held = "held"  # too far from the last one: an admin has to confirm it


class ExchangeRate(UUIDPkMixin, CreatedAtMixin, Base):
    """How much of `quote` one unit of `base` was worth on a day."""

    __tablename__ = "exchange_rates"

    base: Mapped[str] = mapped_column(CHAR(3))
    quote: Mapped[str] = mapped_column(CHAR(3))
    day: Mapped[dt.date]
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    status: Mapped[str] = mapped_column(String(10))
    confirmed_by: Mapped[uuid.UUID | None]  # the admin who allowed a held one

    __table_args__ = (
        UniqueConstraint("base", "quote", "day", name="uq_exchange_rates_base_quote_day"),
        CheckConstraint("rate > 0", name="rate_positive"),
        CheckConstraint("status IN ('active', 'held')", name="status_known"),
    )
