"""cancellation policies CP3: the text from before policies, and the setting they replaced, go

The texts are gone for good: a downgrade brings the column back empty. Export them first (ADR 12).
The version before this one doesn't use either any more.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-22 19:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("tours", "cancellation_policy")
    op.execute("DELETE FROM platform_settings WHERE key = 'cancellation_cutoff_hours'")


def downgrade() -> None:
    op.add_column("tours", sa.Column("cancellation_policy", sa.Text(), nullable=True))
