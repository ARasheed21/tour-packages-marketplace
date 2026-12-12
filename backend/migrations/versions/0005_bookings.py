"""bookings

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-12 02:48:39.088285
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "bookings",
        sa.Column("tour_id", sa.Uuid(), nullable=False),
        sa.Column("tour_date_id", sa.Uuid(), nullable=False),
        sa.Column("traveler_id", sa.Uuid(), nullable=False),
        sa.Column("number_of_travelers", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("total_price", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("currency", sa.CHAR(length=3), server_default="USD", nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending", "accepted", "rejected", "cancelled", "completed", name="booking_status"
            ),
            nullable=False,
        ),
        sa.Column("contact_name", sa.String(length=120), nullable=False),
        sa.Column("contact_email", sa.String(length=320), nullable=False),
        sa.Column("contact_phone", sa.String(length=32), nullable=True),
        sa.Column("traveler_note", sa.Text(), nullable=True),
        sa.Column("provider_note", sa.Text(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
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
        sa.CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)",
            name=op.f("ck_bookings_cancelled_has_date"),
        ),
        sa.CheckConstraint("currency = 'USD'", name=op.f("ck_bookings_currency_usd")),
        sa.CheckConstraint("number_of_travelers >= 1", name=op.f("ck_bookings_travelers_positive")),
        sa.CheckConstraint(
            "total_price = unit_price * number_of_travelers", name=op.f("ck_bookings_total_matches")
        ),
        sa.ForeignKeyConstraint(
            ["tour_date_id"], ["tour_dates.id"], name=op.f("fk_bookings_tour_date_id_tour_dates")
        ),
        sa.ForeignKeyConstraint(["tour_id"], ["tours.id"], name=op.f("fk_bookings_tour_id_tours")),
        sa.ForeignKeyConstraint(
            ["traveler_id"], ["users.id"], name=op.f("fk_bookings_traveler_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bookings")),
        sa.UniqueConstraint(
            "traveler_id", "idempotency_key", name="uq_bookings_traveler_id_idempotency_key"
        ),
    )
    op.create_index(op.f("ix_bookings_tour_date_id"), "bookings", ["tour_date_id"], unique=False)
    op.create_index("ix_bookings_tour_id_id", "bookings", ["tour_id", "id"], unique=False)
    op.create_index("ix_bookings_traveler_id_id", "bookings", ["traveler_id", "id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_bookings_traveler_id_id", table_name="bookings")
    op.drop_index("ix_bookings_tour_id_id", table_name="bookings")
    op.drop_index(op.f("ix_bookings_tour_date_id"), table_name="bookings")
    op.drop_table("bookings")
    op.execute("DROP TYPE booking_status")
    # These only count bookings, and there are none any more.
    op.execute("UPDATE tour_dates SET reserved_capacity = 0")
    op.execute("UPDATE tours SET booking_count = 0")
