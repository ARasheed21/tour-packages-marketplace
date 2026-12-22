import datetime as dt
import uuid
from collections.abc import Iterable
from decimal import Decimal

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
