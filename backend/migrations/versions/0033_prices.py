"""prices: one per date, the "from" price of a tour and a log of changes

The version before runs on while this one starts: it ignores the new columns, and a tour it adds
has no "from" price yet, which counts as the tour's own price.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-25 03:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tours", sa.Column("from_price", sa.Numeric(10, 2), nullable=True))
    op.execute("UPDATE tours SET from_price = price_per_person WHERE price_per_person IS NOT NULL")
    op.add_column("tour_dates", sa.Column("price_per_person", sa.Numeric(10, 2), nullable=True))
    op.create_check_constraint(
        op.f("ck_tour_dates_price_positive"), "tour_dates", "price_per_person > 0"
    )
    op.create_table(
        "price_changes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tour_id", sa.Uuid(), nullable=False),
        sa.Column("tour_date_id", sa.Uuid(), nullable=True),
        sa.Column("old_price", sa.Numeric(10, 2), nullable=True),
        sa.Column("new_price", sa.Numeric(10, 2), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tour_id"],
            ["tours.id"],
            name=op.f("fk_price_changes_tour_id_tours"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tour_date_id", "tour_id"],
            ["tour_dates.id", "tour_dates.tour_id"],
            name="fk_price_changes_date_of_tour",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_price_changes_actor_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_price_changes")),
    )
    op.create_index(
        "ix_price_changes_tour_id_created_at", "price_changes", ["tour_id", "created_at"]
    )
    op.create_index(
        "ix_price_changes_tour_date_id_created_at", "price_changes", ["tour_date_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_table("price_changes")
    op.drop_constraint(op.f("ck_tour_dates_price_positive"), "tour_dates", type_="check")
    op.drop_column("tour_dates", "price_per_person")
    op.drop_column("tours", "from_price")
