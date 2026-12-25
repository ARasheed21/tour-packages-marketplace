"""price suggestions, the lowest price per tour, and which suggestion a price change came from

The version before runs on while this one starts: it knows none of this, and the new column of
the price log may be empty.

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-25 12:10:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _time(name: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "price_suggestions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tour_id", sa.Uuid(), nullable=False),
        sa.Column("tour_date_id", sa.Uuid(), nullable=False),
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("current_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("suggested_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("reasons", postgresql.JSONB(), nullable=False),
        sa.Column("evidence", sa.String(10), nullable=False),
        sa.Column("facts", postgresql.JSONB(), nullable=False),
        sa.Column("engine_version", sa.String(20), nullable=False),
        sa.Column("policy_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("dismiss_reason", sa.String(20), nullable=True),
        _time("created_at"),
        _time("answered_at", nullable=True),
        _time("expires_at"),
        sa.CheckConstraint(
            "current_price > 0 AND suggested_price > 0",
            name=op.f("ck_price_suggestions_prices_positive"),
        ),
        sa.CheckConstraint(
            "suggested_price <> current_price", name=op.f("ck_price_suggestions_price_differs")
        ),
        sa.CheckConstraint(
            "status IN ('open', 'used', 'dismissed', 'expired')",
            name=op.f("ck_price_suggestions_status_known"),
        ),
        sa.CheckConstraint(
            "evidence IN ('good', 'limited')", name=op.f("ck_price_suggestions_evidence_known")
        ),
        sa.CheckConstraint(
            "dismiss_reason IN ('too_high', 'too_low', 'wrong_time', 'other')",
            name=op.f("ck_price_suggestions_dismiss_reason_known"),
        ),
        sa.CheckConstraint(
            "dismiss_reason IS NULL OR status = 'dismissed'",
            name=op.f("ck_price_suggestions_reason_only_dismissed"),
        ),
        sa.CheckConstraint(
            "(status IN ('used', 'dismissed')) = (answered_at IS NOT NULL)",
            name=op.f("ck_price_suggestions_answered_has_date"),
        ),
        sa.ForeignKeyConstraint(
            ["tour_date_id", "tour_id"],
            ["tour_dates.id", "tour_dates.tour_id"],
            name="fk_price_suggestions_date_of_tour",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["provider_profiles.id"],
            name=op.f("fk_price_suggestions_provider_id_provider_profiles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_price_suggestions")),
    )
    op.create_index(
        "uq_price_suggestions_open",
        "price_suggestions",
        ["tour_date_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )
    op.create_index(
        "ix_price_suggestions_tour_date_id_answered_at",
        "price_suggestions",
        ["tour_date_id", "answered_at"],
    )
    op.create_index(
        "ix_price_suggestions_expires_at",
        "price_suggestions",
        ["expires_at"],
        postgresql_where=sa.text("status = 'open'"),
    )
    op.create_index("ix_price_suggestions_created_at", "price_suggestions", ["created_at"])
    op.create_index(op.f("ix_price_suggestions_provider_id"), "price_suggestions", ["provider_id"])
    op.create_index(
        "ix_price_suggestions_open_tour_id",
        "price_suggestions",
        ["tour_id"],
        postgresql_where=sa.text("status = 'open'"),
    )

    op.create_table(
        "price_lowest",
        sa.Column("tour_id", sa.Uuid(), nullable=False),
        sa.Column("lowest_price", sa.Numeric(10, 2), nullable=False),
        sa.CheckConstraint("lowest_price > 0", name=op.f("ck_price_lowest_price_positive")),
        sa.ForeignKeyConstraint(
            ["tour_id"],
            ["tours.id"],
            name=op.f("fk_price_lowest_tour_id_tours"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("tour_id", name=op.f("pk_price_lowest")),
    )

    op.add_column("price_changes", sa.Column("suggestion_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_price_changes_suggestion_id_price_suggestions"),
        "price_changes",
        "price_suggestions",
        ["suggestion_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_price_changes_suggestion_id"), "price_changes", ["suggestion_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_price_changes_suggestion_id"), "price_changes")
    op.drop_constraint(
        op.f("fk_price_changes_suggestion_id_price_suggestions"),
        "price_changes",
        type_="foreignkey",
    )
    op.drop_column("price_changes", "suggestion_id")
    op.drop_table("price_lowest")
    op.drop_table("price_suggestions")
