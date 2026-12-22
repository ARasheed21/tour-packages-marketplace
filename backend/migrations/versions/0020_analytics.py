"""Analytics AN1: events, daily totals, offer history, days, salts and cursors

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-22 03:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analytics_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(6), nullable=False),
        sa.Column("visit", sa.LargeBinary()),
        sa.Column("owner_id", sa.Uuid()),
        sa.Column("subject_id", sa.Uuid()),
        sa.Column("country", sa.CHAR(2)),
        sa.Column("device", sa.String(10)),
        sa.Column("channel", sa.String(10)),
        sa.Column("props", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_analytics_events"),
    )
    op.create_index("ix_analytics_events_day_name", "analytics_events", ["day", "name"])

    op.create_table(
        "analytics_rollups",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("rollup", sa.String(40), nullable=False),
        sa.Column("event", sa.String(40), nullable=False),
        sa.Column("key", sa.LargeBinary(), nullable=False),
        sa.Column("owner_id", sa.Uuid()),
        sa.Column("subject_id", sa.Uuid()),
        sa.Column("dims", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("events", sa.Integer(), nullable=False),
        sa.Column("visits", sa.Integer(), nullable=False),
        sa.Column("value", sa.Numeric(16, 2)),
        sa.PrimaryKeyConstraint("day", "rollup", "event", "key", name="pk_analytics_rollups"),
    )
    op.create_index(
        "ix_analytics_rollups_owner", "analytics_rollups", ["rollup", "owner_id", "day"]
    )
    op.create_index(
        "ix_analytics_rollups_subject", "analytics_rollups", ["rollup", "subject_id", "day"]
    )

    op.create_table(
        "analytics_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("values", postgresql.JSONB(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("id", name="pk_analytics_history"),
    )
    op.create_index(
        "uq_analytics_history_current",
        "analytics_history",
        ["kind", "item_id"],
        unique=True,
        postgresql_where=sa.text("valid_to IS NULL"),
    )
    op.create_index(
        "ix_analytics_history_subject", "analytics_history", ["kind", "subject_id", "valid_from"]
    )

    op.create_table(
        "analytics_days",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("rolled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("purged_at", sa.DateTime(timezone=True)),
        sa.Column("events", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("day", name="pk_analytics_days"),
    )
    op.create_table(
        "analytics_salts",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("salt", sa.LargeBinary(), nullable=False),
        sa.PrimaryKeyConstraint("day", name="pk_analytics_salts"),
    )
    op.create_table(
        "analytics_cursors",
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("after", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("kind", name="pk_analytics_cursors"),
    )


def downgrade() -> None:
    for table in ("cursors", "salts", "days", "history", "rollups", "events"):
        op.drop_table(f"analytics_{table}")
