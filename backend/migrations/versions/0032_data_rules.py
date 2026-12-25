"""rules that only the code kept, and indexes for deleting old sign-ins

A booking's date is one of its tour's, a review is of its booking's tour and by its traveler, a
date ends after it starts, and a booking has a price. The version before keeps all of them, so it
runs on while this one starts. A row that breaks one stops the migration, and the deploy with it.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-25 02:30:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_check_constraint(
        op.f("ck_tour_dates_ends_after_start"), "tour_dates", "ends_at > starts_at"
    )
    op.create_unique_constraint("uq_tour_dates_id_tour_id", "tour_dates", ["id", "tour_id"])

    op.create_check_constraint(op.f("ck_bookings_price_positive"), "bookings", "unit_price > 0")
    op.create_unique_constraint(
        "uq_bookings_id_tour_id_traveler_id", "bookings", ["id", "tour_id", "traveler_id"]
    )
    op.create_foreign_key(
        "fk_bookings_tour_date_of_tour",
        "bookings",
        "tour_dates",
        ["tour_date_id", "tour_id"],
        ["id", "tour_id"],
    )
    op.drop_constraint("fk_bookings_tour_date_id_tour_dates", "bookings", type_="foreignkey")

    op.create_foreign_key(
        "fk_reviews_booking_of_traveler",
        "reviews",
        "bookings",
        ["booking_id", "tour_id", "traveler_id"],
        ["id", "tour_id", "traveler_id"],
    )
    op.drop_constraint("fk_reviews_booking_id_bookings", "reviews", type_="foreignkey")

    op.create_index(op.f("ix_refresh_tokens_expires_at"), "refresh_tokens", ["expires_at"])
    op.create_index(op.f("ix_refresh_tokens_replaced_by_id"), "refresh_tokens", ["replaced_by_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_refresh_tokens_replaced_by_id"), "refresh_tokens")
    op.drop_index(op.f("ix_refresh_tokens_expires_at"), "refresh_tokens")

    op.create_foreign_key(
        "fk_reviews_booking_id_bookings", "reviews", "bookings", ["booking_id"], ["id"]
    )
    op.drop_constraint("fk_reviews_booking_of_traveler", "reviews", type_="foreignkey")

    op.create_foreign_key(
        "fk_bookings_tour_date_id_tour_dates", "bookings", "tour_dates", ["tour_date_id"], ["id"]
    )
    op.drop_constraint("fk_bookings_tour_date_of_tour", "bookings", type_="foreignkey")
    op.drop_constraint("uq_bookings_id_tour_id_traveler_id", "bookings", type_="unique")
    op.drop_constraint(op.f("ck_bookings_price_positive"), "bookings", type_="check")
    op.drop_constraint("uq_tour_dates_id_tour_id", "tour_dates", type_="unique")
    op.drop_constraint(op.f("ck_tour_dates_ends_after_start"), "tour_dates", type_="check")
