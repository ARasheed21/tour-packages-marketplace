"""reviews: whether the traveler is confirmed, and ratings from those only

Confirmed: they paid the booking online with real money, or sign in with Google. The version
before keeps working while both run: its new reviews are not confirmed, and the ratings it writes
are corrected with the tour's next review.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-24 23:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RATINGS = """
UPDATE tours SET review_count = found.count, average_rating = found.average
FROM (
    SELECT t.id, count(r.id) AS count, coalesce(round(avg(r.rating), 2), 0) AS average
    FROM tours t LEFT JOIN reviews r ON r.tour_id = t.id AND r.status = 'visible' {only}
    GROUP BY t.id
) AS found
WHERE found.id = tours.id
  AND (tours.review_count, tours.average_rating) IS DISTINCT FROM (found.count, found.average)
"""


def upgrade() -> None:
    op.add_column(
        "reviews",
        sa.Column("confirmed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.execute("""
        UPDATE reviews SET confirmed = true
        WHERE EXISTS (SELECT 1 FROM user_identities i WHERE i.user_id = reviews.traveler_id)
           OR EXISTS (
               SELECT 1 FROM payments p
               WHERE p.reference_type = 'booking' AND p.reference_id = reviews.booking_id
                 AND p.mode = 'live' AND p.paid_at IS NOT NULL
           )
    """)
    op.execute(_RATINGS.format(only="AND r.confirmed"))


def downgrade() -> None:
    op.drop_column("reviews", "confirmed")
    op.execute(_RATINGS.format(only=""))
