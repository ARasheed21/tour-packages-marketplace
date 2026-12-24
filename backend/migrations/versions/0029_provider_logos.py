"""provider logos: uploaded through the media service

Only a new column, so the version before keeps working while both run. The addresses that
providers typed before stay in logo_url, which nothing reads any more.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-24 14:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("provider_profiles", sa.Column("logo_media_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_provider_profiles_logo_media_id_media"),
        "provider_profiles",
        "media",
        ["logo_media_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        op.f("uq_provider_profiles_logo_media_id"), "provider_profiles", ["logo_media_id"]
    )


def downgrade() -> None:
    op.drop_column("provider_profiles", "logo_media_id")
