"""payments PY3: the ledger, what providers earn, and their bank details

Payments from before get their rows from the application a moment after it has started
(app/modules/payments/ledger.py, catch_up), and so do those that the version before handles while
both run.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-23 01:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACCOUNTS = "('gateway', 'held', 'payee', 'commission', 'platform', 'paid_out')"


def _moment(name: str, default: bool = True) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.func.now() if default else None,
        nullable=False,
    )


def upgrade() -> None:
    op.add_column(
        "payment_refunds",
        sa.Column("in_ledger", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_table(
        "ledger_transfers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(100), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("payee_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(4), nullable=False),
        sa.Column("from_account", sa.String(20), nullable=False),
        sa.Column("to_account", sa.String(20), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        _moment("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_ledger_transfers"),
        sa.UniqueConstraint("key", name="uq_ledger_transfers_key"),
        sa.ForeignKeyConstraint(
            ["payment_id"], ["payments.id"], name="fk_ledger_transfers_payment_id_payments"
        ),
        sa.CheckConstraint("amount_minor > 0", name=op.f("ck_ledger_transfers_amount_positive")),
        sa.CheckConstraint(
            "from_account <> to_account", name=op.f("ck_ledger_transfers_accounts_differ")
        ),
        sa.CheckConstraint(
            f"from_account IN {_ACCOUNTS}", name=op.f("ck_ledger_transfers_from_known")
        ),
        sa.CheckConstraint(f"to_account IN {_ACCOUNTS}", name=op.f("ck_ledger_transfers_to_known")),
        sa.CheckConstraint("mode IN ('test', 'live')", name=op.f("ck_ledger_transfers_mode_known")),
    )
    op.create_index("ix_ledger_transfers_payment_id", "ledger_transfers", ["payment_id"])
    op.create_index("ix_ledger_transfers_payee_id", "ledger_transfers", ["payee_id", "mode"])
    # As in the audit log: only a maintenance session that says so may change a row.
    op.execute("""
        CREATE FUNCTION ledger_transfers_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF current_setting('ledger.maintenance', true) = 'on' THEN
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
          END IF;
          RAISE EXCEPTION 'ledger_transfers is append-only'
            USING ERRCODE = 'insufficient_privilege';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER ledger_transfers_no_update BEFORE UPDATE OR DELETE ON ledger_transfers
        FOR EACH ROW EXECUTE FUNCTION ledger_transfers_guard()
    """)
    op.execute("""
        CREATE TRIGGER ledger_transfers_no_truncate BEFORE TRUNCATE ON ledger_transfers
        FOR EACH STATEMENT EXECUTE FUNCTION ledger_transfers_guard()
    """)

    op.create_table(
        "payment_earnings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("payee_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(4), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("limit_minor", sa.BigInteger(), nullable=False),
        sa.Column("kept_minor", sa.BigInteger(), nullable=False),
        sa.Column("commission_minor", sa.BigInteger(), nullable=False),
        sa.Column("share_minor", sa.BigInteger(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        _moment("closed_at", default=False),
        _moment("ready_at", default=False),
        _moment("created_at"),
        _moment("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_payment_earnings"),
        sa.UniqueConstraint("payment_id", name="uq_payment_earnings_payment_id"),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="fk_payment_earnings_payment_id_payments",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("mode IN ('test', 'live')", name=op.f("ck_payment_earnings_mode_known")),
        sa.CheckConstraint(
            "kept_minor BETWEEN 0 AND limit_minor", name=op.f("ck_payment_earnings_kept_in_range")
        ),
        sa.CheckConstraint(
            "commission_minor >= 0 AND share_minor >= 0"
            " AND commission_minor + share_minor = kept_minor",
            name=op.f("ck_payment_earnings_parts_add_up"),
        ),
        sa.CheckConstraint(
            "ready_at >= closed_at", name=op.f("ck_payment_earnings_ready_after_closed")
        ),
    )
    op.create_index("ix_payment_earnings_payee_id_id", "payment_earnings", ["payee_id", "id"])

    op.create_table(
        "payout_details",
        sa.Column("payee_id", sa.Uuid(), nullable=False),
        sa.Column("secret", sa.Text(), nullable=False),
        sa.Column("last4", sa.String(4), nullable=False),
        _moment("changed_at", default=False),
        _moment("created_at"),
        _moment("updated_at"),
        sa.PrimaryKeyConstraint("payee_id", name="pk_payout_details"),
    )


def downgrade() -> None:
    op.drop_table("payout_details")
    op.drop_table("payment_earnings")
    op.drop_table("ledger_transfers")
    op.execute("DROP FUNCTION ledger_transfers_guard()")
    op.drop_column("payment_refunds", "in_ledger")
