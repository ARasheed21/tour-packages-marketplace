"""tours

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-12 01:01:20.011574
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tours",
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=True),
        sa.Column("destination_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("short_description", sa.String(length=300), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("duration_days", sa.Integer(), nullable=True),
        sa.Column("price_per_person", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("currency", sa.CHAR(length=3), server_default="USD", nullable=False),
        sa.Column("max_group_size", sa.Integer(), nullable=True),
        sa.Column("meeting_point", sa.String(length=500), nullable=True),
        sa.Column(
            "included_items",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "excluded_items",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("cancellation_policy", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "draft",
                "pending_review",
                "published",
                "rejected",
                "unpublished",
                "hidden",
                "archived",
                name="tour_status",
            ),
            nullable=False,
        ),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("is_featured", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "average_rating",
            sa.Numeric(precision=3, scale=2),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("review_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("booking_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("currency = 'USD'", name=op.f("ck_tours_currency_usd")),
        sa.CheckConstraint(
            "status <> 'published' OR published_at IS NOT NULL",
            name=op.f("ck_tours_published_has_date"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('pending_review', 'published') OR (short_description IS NOT NULL AND description IS NOT NULL AND category_id IS NOT NULL AND destination_id IS NOT NULL AND duration_days IS NOT NULL AND price_per_person IS NOT NULL AND max_group_size IS NOT NULL AND meeting_point IS NOT NULL)",
            name=op.f("ck_tours_complete_for_review"),
        ),
        sa.CheckConstraint("duration_days >= 1", name=op.f("ck_tours_duration_positive")),
        sa.CheckConstraint("max_group_size >= 1", name=op.f("ck_tours_group_size_positive")),
        sa.CheckConstraint("price_per_person > 0", name=op.f("ck_tours_price_positive")),
        sa.ForeignKeyConstraint(
            ["category_id"], ["categories.id"], name=op.f("fk_tours_category_id_categories")
        ),
        sa.ForeignKeyConstraint(
            ["destination_id"],
            ["destinations.id"],
            name=op.f("fk_tours_destination_id_destinations"),
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["provider_profiles.id"],
            name=op.f("fk_tours_provider_id_provider_profiles"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tours")),
        sa.UniqueConstraint("slug", name=op.f("uq_tours_slug")),
    )
    op.create_index(op.f("ix_tours_category_id"), "tours", ["category_id"], unique=False)
    op.create_index(op.f("ix_tours_destination_id"), "tours", ["destination_id"], unique=False)
    op.create_index("ix_tours_provider_id_id", "tours", ["provider_id", "id"], unique=False)
    op.create_index(
        "ix_tours_status_published_at", "tours", ["status", "published_at", "id"], unique=False
    )
    op.create_index(
        "ix_tours_title_trgm",
        "tours",
        ["title"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"title": "gin_trgm_ops"},
    )
    op.create_table(
        "tour_dates",
        sa.Column("tour_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("reserved_capacity", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("status", sa.Enum("open", "closed", name="tour_date_status"), nullable=False),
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
        sa.CheckConstraint("capacity >= 1", name=op.f("ck_tour_dates_capacity_positive")),
        sa.CheckConstraint(
            "reserved_capacity >= 0 AND reserved_capacity <= capacity",
            name=op.f("ck_tour_dates_reserved_in_range"),
        ),
        sa.ForeignKeyConstraint(
            ["tour_id"], ["tours.id"], name=op.f("fk_tour_dates_tour_id_tours"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tour_dates")),
        sa.UniqueConstraint("tour_id", "date", name="uq_tour_dates_tour_id_date"),
    )
    op.create_table(
        "tour_images",
        sa.Column("tour_id", sa.Uuid(), nullable=False),
        sa.Column("storage_key", sa.String(length=255), nullable=False),
        sa.Column("alt_text", sa.String(length=200), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tour_id"], ["tours.id"], name=op.f("fk_tour_images_tour_id_tours"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tour_images")),
    )
    op.create_index(op.f("ix_tour_images_tour_id"), "tour_images", ["tour_id"], unique=False)
    op.create_index(
        "ix_destinations_name_trgm",
        "destinations",
        ["name"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"name": "gin_trgm_ops"},
    )


def downgrade() -> None:
    op.drop_index(
        "ix_destinations_name_trgm",
        table_name="destinations",
        postgresql_using="gin",
        postgresql_ops={"name": "gin_trgm_ops"},
    )
    op.drop_index(op.f("ix_tour_images_tour_id"), table_name="tour_images")
    op.drop_table("tour_images")
    op.drop_table("tour_dates")
    op.drop_index(
        "ix_tours_title_trgm",
        table_name="tours",
        postgresql_using="gin",
        postgresql_ops={"title": "gin_trgm_ops"},
    )
    op.drop_index("ix_tours_status_published_at", table_name="tours")
    op.drop_index("ix_tours_provider_id_id", table_name="tours")
    op.drop_index(op.f("ix_tours_destination_id"), table_name="tours")
    op.drop_index(op.f("ix_tours_category_id"), table_name="tours")
    op.drop_table("tours")
    sa.Enum(name="tour_date_status").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="tour_status").drop(op.get_bind(), checkfirst=True)
