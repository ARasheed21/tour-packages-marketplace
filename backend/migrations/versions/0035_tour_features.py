"""tour features: what a provider says a tour offers, yes or no

The version before runs on while this one starts: it doesn't know the table.

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-26 18:10:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tour_features",
        sa.Column("tour_id", sa.Uuid(), nullable=False),
        sa.Column("feature", sa.String(40), nullable=False),
        sa.Column("offered", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tour_id"],
            ["tours.id"],
            name=op.f("fk_tour_features_tour_id_tours"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("tour_id", "feature", name=op.f("pk_tour_features")),
    )
    op.create_index(
        "ix_tour_features_feature_offered_tour_id",
        "tour_features",
        ["feature", "offered", "tour_id"],
    )


def downgrade() -> None:
    op.drop_table("tour_features")
