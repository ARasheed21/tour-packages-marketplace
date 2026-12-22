"""Analytics AN2: how many events were dropped, for the health report

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-22 08:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analytics_drops",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("source", sa.String(6), nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("events", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("day", "source", "reason", name="pk_analytics_drops"),
    )


def downgrade() -> None:
    op.drop_table("analytics_drops")
