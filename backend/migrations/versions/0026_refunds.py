"""payments PY2: refunds

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-22 23:55:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ATTENTION = "ck_payments_attention_known"

# What PY1 asked a person to return by hand becomes a refund. Whatever was returned in the
# dashboard already isn't sent again: the worker asks for the total first.
_OWED = """
WITH first_paid AS (
    SELECT DISTINCT ON (payment_id) payment_id, gateway, gateway_transaction_id
    FROM payment_attempts WHERE status = 'paid'
    ORDER BY payment_id, finished_at, id
), owed AS (
    -- it came too late
    SELECT p.id, f.gateway, f.gateway_transaction_id AS transaction_id, p.amount_minor AS amount,
           'paid_late' AS reason
    FROM payments p JOIN first_paid f ON f.payment_id = p.id
    WHERE p.needs_attention = 'paid_late'
    UNION
    -- a second page was paid as well
    SELECT p.id, a.gateway, a.gateway_transaction_id, p.amount_minor, 'paid_twice'
    FROM payments p JOIN first_paid f ON f.payment_id = p.id
    JOIN payment_attempts a ON a.payment_id = p.id AND a.status = 'paid'
        AND a.gateway_transaction_id <> f.gateway_transaction_id
    UNION
    -- the same page was paid twice: only the message knows the second transaction
    SELECT p.id, c.gateway, c.transaction_id, p.amount_minor, 'paid_twice'
    FROM payments p JOIN payment_callbacks c ON c.payment_id = p.id AND c.outcome = 'paid_twice'
    UNION
    -- a paid booking was cancelled: what the penalty doesn't take, half a piastre up for it
    SELECT p.id, f.gateway, f.gateway_transaction_id,
           p.amount_minor - div(
               2 * p.amount_minor::numeric * least(p.price_minor, round(b.penalty_amount * 100))
                   + p.price_minor,
               2 * p.price_minor
           )::bigint,
           'cancelled'
    FROM payments p JOIN first_paid f ON f.payment_id = p.id
    JOIN bookings b ON p.reference_type = 'booking' AND b.id = p.reference_id
    WHERE b.status = 'cancelled' AND p.state = 'paid'
        AND p.needs_attention IS DISTINCT FROM 'paid_late' AND b.penalty_amount IS NOT NULL
)
INSERT INTO payment_refunds (id, payment_id, gateway, transaction_id, amount_minor, reason)
-- These come before every later refund of the same payment: the worker goes by the id.
SELECT ('00000000' || substr(gen_random_uuid()::text, 9))::uuid, id, gateway, transaction_id, amount, reason FROM owed WHERE amount > 0
"""


def _attention(values: str) -> None:
    op.drop_constraint(op.f(_ATTENTION), "payments", type_="check")
    op.create_check_constraint(op.f(_ATTENTION), "payments", f"needs_attention IN ({values})")


def upgrade() -> None:
    op.create_table(
        "payment_refunds",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("gateway", sa.String(20), nullable=False),
        sa.Column("transaction_id", sa.String(64), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("requested_by", sa.Uuid()),
        sa.Column("status", sa.String(20), server_default="due", nullable=False),
        sa.Column("tries", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column(
            "next_try_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("gateway_refund_id", sa.String(64)),
        sa.Column("problem", sa.String(40)),
        sa.Column("done_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_payment_refunds"),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="fk_payment_refunds_payment_id_payments",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("amount_minor > 0", name=op.f("ck_payment_refunds_amount_positive")),
        sa.CheckConstraint(
            "reason IN ('cancelled', 'paid_late', 'paid_twice', 'admin')",
            name=op.f("ck_payment_refunds_reason_known"),
        ),
        sa.CheckConstraint(
            "status IN ('due', 'sending', 'done', 'needs_attention', 'closed')",
            name=op.f("ck_payment_refunds_status_known"),
        ),
        sa.CheckConstraint(
            "(status = 'done') = (done_at IS NOT NULL)",
            name=op.f("ck_payment_refunds_done_has_date"),
        ),
    )
    op.create_index("ix_payment_refunds_payment_id_id", "payment_refunds", ["payment_id", "id"])
    op.create_index(
        "ix_payment_refunds_transaction", "payment_refunds", ["gateway", "transaction_id"]
    )
    op.create_index(
        "ix_payment_refunds_next_try_at",
        "payment_refunds",
        ["next_try_at"],
        postgresql_where=sa.text("status IN ('due', 'sending')"),
    )
    op.create_index(
        "uq_payment_refunds_sending",
        "payment_refunds",
        ["gateway", "transaction_id"],
        unique=True,
        postgresql_where=sa.text("status = 'sending'"),
    )
    _attention("'paid_late', 'paid_twice', 'refund_failed'")
    op.execute(_OWED)
    op.execute(
        "UPDATE payments p SET needs_attention = NULL WHERE needs_attention IS NOT NULL"
        " AND EXISTS (SELECT 1 FROM payment_refunds r"
        " WHERE r.payment_id = p.id AND r.reason = p.needs_attention)"
    )


def downgrade() -> None:
    # Money that still has to go back is a person's work again. There is no word for a
    # cancelled booking's: the booking itself shows that one.
    op.execute("UPDATE payments SET needs_attention = NULL WHERE needs_attention = 'refund_failed'")
    op.execute(
        "UPDATE payments p SET needs_attention = r.reason FROM payment_refunds r"
        " WHERE r.payment_id = p.id AND r.reason IN ('paid_late', 'paid_twice')"
        " AND r.status NOT IN ('done', 'closed')"
    )
    _attention("'paid_late', 'paid_twice'")
    op.drop_table("payment_refunds")
