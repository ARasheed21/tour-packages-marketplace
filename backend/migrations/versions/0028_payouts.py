"""payments PY4: payouts and their receipts

Only new tables, so the version before keeps working while both run.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-23 04:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUSES = "('draft', 'issued', 'confirmed', 'problem', 'cancelled')"


def _now(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _moment(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def upgrade() -> None:
    op.create_table(
        "payouts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payee_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(4), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("total_minor", sa.BigInteger(), nullable=False),
        sa.Column("number", sa.String(30), nullable=True),
        sa.Column("payer_name", sa.Text(), nullable=False),
        sa.Column("payee_name", sa.Text(), nullable=False),
        sa.Column("account_last4", sa.String(4), nullable=True),
        _moment("account_changed_at"),
        sa.Column("prepared_by", sa.Uuid(), nullable=False),
        sa.Column("issued_by", sa.Uuid(), nullable=True),
        _moment("issued_at"),
        sa.Column("transfer_date", sa.Date(), nullable=True),
        sa.Column("bank_reference", sa.Text(), nullable=True),
        sa.Column("proof_id", sa.Uuid(), nullable=True),
        _moment("answered_at"),
        sa.Column("problem_note", sa.Text(), nullable=True),
        _moment("solved_at"),
        sa.Column("solved_by", sa.Uuid(), nullable=True),
        sa.Column("solved_note", sa.Text(), nullable=True),
        _moment("reminded_at"),
        sa.Column("cancelled_by", sa.Uuid(), nullable=True),
        _moment("cancelled_at"),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        _now("created_at"),
        _now("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_payouts"),
        sa.UniqueConstraint("number", name="uq_payouts_number"),
        sa.CheckConstraint("mode IN ('test', 'live')", name=op.f("ck_payouts_mode_known")),
        sa.CheckConstraint(f"status IN {_STATUSES}", name=op.f("ck_payouts_status_known")),
        sa.CheckConstraint("total_minor > 0", name=op.f("ck_payouts_total_positive")),
        sa.CheckConstraint(
            "(number IS NULL) = (issued_at IS NULL) AND (number IS NULL) = (transfer_date IS NULL)"
            " AND (number IS NULL) = (bank_reference IS NULL)",
            name=op.f("ck_payouts_issued_together"),
        ),
        sa.CheckConstraint(
            "CASE status WHEN 'draft' THEN number IS NULL WHEN 'cancelled' THEN true"
            " ELSE number IS NOT NULL END",
            name=op.f("ck_payouts_number_fits_status"),
        ),
        sa.CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)",
            name=op.f("ck_payouts_cancelled_has_date"),
        ),
    )
    op.create_index("ix_payouts_payee_id_id", "payouts", ["payee_id", "id"])
    op.create_index("ix_payouts_status", "payouts", ["status"])

    op.create_table(
        "payout_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payout_id", sa.Uuid(), nullable=False),
        sa.Column("earning_id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("nth", sa.SmallInteger(), nullable=False),
        sa.Column("reference_type", sa.String(20), nullable=False),
        sa.Column("reference_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("day", sa.Date(), nullable=True),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("correction", sa.Boolean(), nullable=False),
        sa.Column("kept_minor", sa.BigInteger(), nullable=False),
        sa.Column("commission_minor", sa.BigInteger(), nullable=False),
        sa.Column("share_minor", sa.BigInteger(), nullable=False),
        _now("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_payout_lines"),
        sa.ForeignKeyConstraint(
            ["payout_id"],
            ["payouts.id"],
            name="fk_payout_lines_payout_id_payouts",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["earning_id"],
            ["payment_earnings.id"],
            name="fk_payout_lines_earning_id_payment_earnings",
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"], ["payments.id"], name="fk_payout_lines_payment_id_payments"
        ),
        sa.UniqueConstraint("payout_id", "earning_id", name="uq_payout_lines_payout_id_earning_id"),
        sa.UniqueConstraint("earning_id", "nth", name="uq_payout_lines_earning_id_nth"),
        sa.CheckConstraint("share_minor <> 0", name=op.f("ck_payout_lines_share_not_zero")),
        sa.CheckConstraint(
            "correction OR share_minor > 0",
            name=op.f("ck_payout_lines_only_corrections_below_zero"),
        ),
        sa.CheckConstraint(
            "commission_minor + share_minor = kept_minor",
            name=op.f("ck_payout_lines_parts_add_up"),
        ),
    )
    op.create_index("ix_payout_lines_payment_id", "payout_lines", ["payment_id"])

    op.create_table(
        "payout_counters",
        sa.Column("mode", sa.String(4), nullable=False),
        sa.Column("year", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("last", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("mode", "year", name="pk_payout_counters"),
    )


def downgrade() -> None:
    op.drop_table("payout_counters")
    op.drop_table("payout_lines")
    op.drop_table("payouts")
