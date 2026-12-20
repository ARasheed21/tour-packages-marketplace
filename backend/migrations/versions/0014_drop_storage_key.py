"""media service M2: tour photos are known by their media item only

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-20 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("tour_images", "storage_key")


def downgrade() -> None:
    # Back as it was in M1: each photo's key is its large version's.
    op.add_column("tour_images", sa.Column("storage_key", sa.String(255), nullable=True))
    op.execute("""
        UPDATE tour_images AS i SET storage_key = m.variants->'large'->>'key'
        FROM media AS m
        WHERE m.id = i.media_id
    """)
