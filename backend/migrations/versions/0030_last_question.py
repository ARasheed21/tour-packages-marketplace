"""payment pages: when the gateway was asked for the last time

Only a new column and its index, so the version before keeps working while both run. Pages that
ended before are asked about once by the next scheduled run.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-24 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "payment_attempts", sa.Column("last_asked_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        "ix_payment_attempts_to_ask",
        "payment_attempts",
        ["expires_at"],
        postgresql_where=sa.text("last_asked_at IS NULL AND status <> 'paid'"),
    )


def downgrade() -> None:
    op.drop_index("ix_payment_attempts_to_ask", table_name="payment_attempts")
    op.drop_column("payment_attempts", "last_asked_at")
