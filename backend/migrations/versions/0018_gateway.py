"""API gateway G1: idempotency records, the block list and rate-limit counters

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-21 13:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "idempotency_records",
        sa.Column("principal", sa.String(80), nullable=False),
        sa.Column("scope", sa.String(80), nullable=False),
        sa.Column("key", sa.String(255), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("status", sa.SmallInteger()),
        sa.Column("body", postgresql.JSONB()),
        sa.Column("headers", postgresql.JSONB()),
        sa.Column("locked_until", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("principal", "scope", "key", name="pk_idempotency_records"),
        sa.CheckConstraint("state IN ('running', 'done')", name="ck_idempotency_records_state"),
    )
    op.create_index("ix_idempotency_records_expires_at", "idempotency_records", ["expires_at"])

    op.create_table(
        "gateway_blocks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("network", postgresql.CIDR(), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("id", name="pk_gateway_blocks"),
        sa.UniqueConstraint("network", name="uq_gateway_blocks_network"),
    )

    # Only used with RATE_LIMIT_STORE=postgres. Unlogged: counts may be lost in a crash, and
    # writing them costs no WAL.
    op.execute("""
        CREATE UNLOGGED TABLE rate_limit_counters (
            key text NOT NULL,
            window_start timestamptz NOT NULL,
            count integer NOT NULL,
            expires_at timestamptz NOT NULL,
            CONSTRAINT pk_rate_limit_counters PRIMARY KEY (key, window_start)
        )
    """)
    op.create_index("ix_rate_limit_counters_expires_at", "rate_limit_counters", ["expires_at"])


def downgrade() -> None:
    op.drop_table("rate_limit_counters")
    op.drop_table("gateway_blocks")
    op.drop_table("idempotency_records")
