"""payments PY1: payments and their attempts, exchange rates, and bookings that wait for payment

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-22 21:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REASONS = "ck_bookings_expired_reason_known"
# What compares the status with a value of its type: it goes while the type is built again.
_STATUS_CHECKS = {
    "ck_bookings_cancelled_has_date": "(status = 'cancelled') = (cancelled_at IS NOT NULL)",
    "ck_bookings_expired_has_reason": "(status = 'expired') = (expired_reason IS NOT NULL)",
    "ck_bookings_closed_has_date": "(status IN ('completed', 'no_show'))"
    " = (completed_at IS NOT NULL)",
    "ck_bookings_cancelled_by_when_cancelled": "cancelled_by IS NULL OR status = 'cancelled'",
    "ck_bookings_penalty_when_due": "penalty_percent IS NULL OR status IN ('cancelled', 'no_show')",
}
_STATUS_INDEXES = {
    "ix_bookings_pending_created_at": ("created_at", "status = 'pending'"),
    "ix_bookings_accepted_tour_date": ("tour_date_id", "status = 'accepted'"),
}


def _created_at() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def _updated_at() -> sa.Column[object]:
    return sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def _create_tables() -> None:
    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("reference_type", sa.String(20), nullable=False),
        sa.Column("reference_id", sa.Uuid(), nullable=False),
        sa.Column("payer_id", sa.Uuid(), nullable=False),
        sa.Column("payee_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(4), nullable=False),
        sa.Column("price_minor", sa.BigInteger(), nullable=False),
        sa.Column("price_currency", sa.CHAR(3), nullable=False),
        sa.Column("rate", sa.Numeric(18, 8), nullable=False),
        sa.Column("rate_day", sa.Date(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("commission_percent", sa.SmallInteger(), nullable=False),
        sa.Column("state", sa.String(20), server_default="unpaid", nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True)),
        sa.Column("needs_attention", sa.String(20)),
        _created_at(),
        _updated_at(),
        sa.PrimaryKeyConstraint("id", name="pk_payments"),
        sa.UniqueConstraint(
            "reference_type", "reference_id", name="uq_payments_reference_type_reference_id"
        ),
        sa.CheckConstraint("mode IN ('test', 'live')", name=op.f("ck_payments_mode_known")),
        sa.CheckConstraint("state IN ('unpaid', 'paid')", name=op.f("ck_payments_state_known")),
        sa.CheckConstraint(
            "(state = 'unpaid') = (paid_at IS NULL)", name=op.f("ck_payments_paid_has_date")
        ),
        sa.CheckConstraint(
            "needs_attention IN ('paid_late', 'paid_twice')",
            name=op.f("ck_payments_attention_known"),
        ),
        sa.CheckConstraint(
            "price_minor > 0 AND amount_minor > 0", name=op.f("ck_payments_amounts_positive")
        ),
        sa.CheckConstraint("rate > 0", name=op.f("ck_payments_rate_positive")),
        sa.CheckConstraint(
            "commission_percent BETWEEN 0 AND 100", name=op.f("ck_payments_commission_in_range")
        ),
    )
    op.create_index(
        "ix_payments_needs_attention",
        "payments",
        ["id"],
        postgresql_where=sa.text("needs_attention IS NOT NULL"),
    )
    op.create_table(
        "payment_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("gateway", sa.String(20), nullable=False),
        sa.Column("mode", sa.String(4), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("gateway_order_id", sa.String(64)),
        sa.Column("gateway_transaction_id", sa.String(64)),
        sa.Column("checkout_url", sa.Text()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        _created_at(),
        _updated_at(),
        sa.PrimaryKeyConstraint("id", name="pk_payment_attempts"),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="fk_payment_attempts_payment_id_payments",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "gateway", "mode", "gateway_order_id", name="uq_payment_attempts_gateway_order"
        ),
        sa.UniqueConstraint(
            "gateway",
            "mode",
            "gateway_transaction_id",
            name="uq_payment_attempts_gateway_transaction",
        ),
        sa.CheckConstraint("mode IN ('test', 'live')", name=op.f("ck_payment_attempts_mode_known")),
        sa.CheckConstraint(
            "status IN ('creating', 'open', 'paid', 'failed', 'closed')",
            name=op.f("ck_payment_attempts_status_known"),
        ),
        sa.CheckConstraint(
            "status <> 'open' OR (gateway_order_id IS NOT NULL AND checkout_url IS NOT NULL)",
            name=op.f("ck_payment_attempts_open_has_link"),
        ),
        sa.CheckConstraint(
            "status <> 'paid' OR gateway_transaction_id IS NOT NULL",
            name=op.f("ck_payment_attempts_paid_has_transaction"),
        ),
    )
    op.create_index("ix_payment_attempts_payment_id_id", "payment_attempts", ["payment_id", "id"])
    op.create_index(
        "uq_payment_attempts_running",
        "payment_attempts",
        ["payment_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('creating', 'open')"),
    )
    op.create_table(
        "payment_callbacks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("gateway", sa.String(20), nullable=False),
        sa.Column("signature", sa.String(128), nullable=False),
        sa.Column("mode", sa.String(4), nullable=False),
        sa.Column("order_id", sa.String(64), nullable=False),
        sa.Column("transaction_id", sa.String(64), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("outcome", sa.String(20)),
        sa.Column("payment_id", sa.Uuid()),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_payment_callbacks"),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="fk_payment_callbacks_payment_id_payments",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("gateway", "signature", name="uq_payment_callbacks_gateway_signature"),
    )
    op.create_index("ix_payment_callbacks_payment_id", "payment_callbacks", ["payment_id"])
    op.create_table(
        "exchange_rates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("base", sa.CHAR(3), nullable=False),
        sa.Column("quote", sa.CHAR(3), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("rate", sa.Numeric(18, 8), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("confirmed_by", sa.Uuid()),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_exchange_rates"),
        sa.UniqueConstraint("base", "quote", "day", name="uq_exchange_rates_base_quote_day"),
        sa.CheckConstraint("rate > 0", name=op.f("ck_exchange_rates_rate_positive")),
        sa.CheckConstraint(
            "status IN ('active', 'held')", name=op.f("ck_exchange_rates_status_known")
        ),
    )


def upgrade() -> None:
    # A new enum value can only be used once it is committed.
    with op.get_context().autocommit_block():
        op.execute(
            "ALTER TYPE booking_status ADD VALUE IF NOT EXISTS 'awaiting_payment' AFTER 'pending'"
        )

    # Defaults everywhere: the version before this one still writes while this one starts.
    op.add_column(
        "bookings",
        sa.Column("payment_required", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("bookings", sa.Column("payment_due_at", sa.DateTime(timezone=True)))
    op.add_column("bookings", sa.Column("commission_percent", sa.SmallInteger()))
    op.add_column(
        "provider_profiles",
        sa.Column("online_payments", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.drop_constraint(op.f(_REASONS), "bookings", type_="check")
    op.create_check_constraint(
        op.f(_REASONS),
        "bookings",
        "expired_reason IN ('no_answer', 'date_passed', 'payment_timeout')",
    )
    op.create_check_constraint(
        op.f("ck_bookings_awaiting_has_deadline"),
        "bookings",
        "status <> 'awaiting_payment' OR (payment_required AND payment_due_at IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_bookings_commission_in_range"), "bookings", "commission_percent BETWEEN 0 AND 100"
    )
    op.create_index(
        "ix_bookings_awaiting_payment_due_at",
        "bookings",
        ["payment_due_at"],
        postgresql_where=sa.text("status = 'awaiting_payment'"),
    )
    _create_tables()


def downgrade() -> None:
    for table in ("exchange_rates", "payment_callbacks", "payment_attempts", "payments"):
        op.drop_table(table)
    op.drop_index("ix_bookings_awaiting_payment_due_at", table_name="bookings")
    for name in ("ck_bookings_awaiting_has_deadline", "ck_bookings_commission_in_range", _REASONS):
        op.drop_constraint(op.f(name), "bookings", type_="check")

    # The version before this one has no such status: a booking that waits for its payment waits
    # for the provider's answer again. Its places stay taken either way.
    conn = op.get_bind()
    waiting = conn.execute(
        sa.text("UPDATE bookings SET status = 'pending' WHERE status = 'awaiting_payment'")
    ).rowcount
    unpaid = conn.execute(
        sa.text(
            "UPDATE bookings SET expired_reason = 'no_answer'"
            " WHERE expired_reason = 'payment_timeout'"
        )
    ).rowcount
    print(f"0025 down: {waiting} bookings wait for an answer again, {unpaid} got another reason")
    op.create_check_constraint(
        op.f(_REASONS), "bookings", "expired_reason IN ('no_answer', 'date_passed')"
    )
    op.drop_column("provider_profiles", "online_payments")
    for column in ("commission_percent", "payment_due_at", "payment_required"):
        op.drop_column("bookings", column)

    # Postgres cannot drop an enum value: build the type again without it.
    for name in _STATUS_CHECKS:
        op.drop_constraint(op.f(name), "bookings", type_="check")
    for name in _STATUS_INDEXES:
        op.drop_index(name, table_name="bookings")
    op.execute("ALTER TYPE booking_status RENAME TO booking_status_old")
    op.execute(
        "CREATE TYPE booking_status AS ENUM ('pending', 'accepted', 'rejected', 'cancelled',"
        " 'completed', 'expired', 'no_show')"
    )
    op.execute(
        "ALTER TABLE bookings ALTER COLUMN status TYPE booking_status"
        " USING status::text::booking_status"
    )
    op.execute("DROP TYPE booking_status_old")
    for name, (column, condition) in _STATUS_INDEXES.items():
        op.create_index(name, "bookings", [column], postgresql_where=sa.text(condition))
    for name, condition in _STATUS_CHECKS.items():
        op.create_check_constraint(op.f(name), "bookings", condition)
