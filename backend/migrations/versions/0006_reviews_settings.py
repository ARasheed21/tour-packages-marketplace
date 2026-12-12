"""reviews settings

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-12 11:47:05.186724
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "platform_settings",
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_platform_settings")),
    )
    op.create_table(
        "reviews",
        sa.Column("booking_id", sa.Uuid(), nullable=False),
        sa.Column("tour_id", sa.Uuid(), nullable=False),
        sa.Column("traveler_id", sa.Uuid(), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("status", sa.Enum("visible", "hidden", name="review_status"), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name=op.f("ck_reviews_rating_in_range")),
        sa.ForeignKeyConstraint(
            ["booking_id"], ["bookings.id"], name=op.f("fk_reviews_booking_id_bookings")
        ),
        sa.ForeignKeyConstraint(["tour_id"], ["tours.id"], name=op.f("fk_reviews_tour_id_tours")),
        sa.ForeignKeyConstraint(
            ["traveler_id"], ["users.id"], name=op.f("fk_reviews_traveler_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reviews")),
        sa.UniqueConstraint("booking_id", name=op.f("uq_reviews_booking_id")),
    )
    op.create_index("ix_reviews_tour_id_id", "reviews", ["tour_id", "id"], unique=False)
    op.create_index(op.f("ix_reviews_traveler_id"), "reviews", ["traveler_id"], unique=False)
    op.alter_column("audit_events", "entity_id", existing_type=sa.UUID(), nullable=True)
    op.create_index(
        "ix_bookings_pending_created_at",
        "bookings",
        ["created_at"],
        unique=False,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.add_column("tours", sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True))
    # The best guess for tours already waiting: they cannot be edited while in review.
    op.execute("UPDATE tours SET submitted_at = updated_at WHERE status = 'pending_review'")


def downgrade() -> None:
    op.drop_column("tours", "submitted_at")
    op.drop_index(
        "ix_bookings_pending_created_at",
        table_name="bookings",
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.execute("DELETE FROM audit_events WHERE entity_id IS NULL")  # settings changes only
    op.alter_column("audit_events", "entity_id", existing_type=sa.UUID(), nullable=False)
    op.drop_index(op.f("ix_reviews_traveler_id"), table_name="reviews")
    op.drop_index("ix_reviews_tour_id_id", table_name="reviews")
    op.drop_table("reviews")
    op.execute("DROP TYPE review_status")
    op.execute("UPDATE tours SET average_rating = 0, review_count = 0")
    op.drop_table("platform_settings")
