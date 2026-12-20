"""media service: the media table, and every tour photo as a media item

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-20 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from uuid6 import uuid7

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Copies on purpose: a migration must not change when the app does.
STATUSES = "('pending', 'uploaded', 'processing', 'ready', 'failed', 'deleted')"
VISIBILITIES = "('public', 'private')"


def upgrade() -> None:
    op.create_table(
        "media",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("visibility", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("filename", sa.Text(), nullable=True),
        sa.Column("declared_type", sa.Text(), nullable=False),
        sa.Column("declared_size", sa.BigInteger(), nullable=True),
        sa.Column("content_type", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("checksum_sha256", sa.Text(), nullable=True),
        sa.Column("raw_key", sa.Text(), nullable=True),
        sa.Column(
            "variants",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("attached_type", sa.Text(), nullable=True),
        sa.Column("attached_id", sa.Uuid(), nullable=True),
        sa.Column("attached_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(f"status IN {STATUSES}", name=op.f("ck_media_status_known")),
        sa.CheckConstraint(f"visibility IN {VISIBILITIES}", name=op.f("ck_media_visibility_known")),
        sa.CheckConstraint(
            "(attached_type IS NULL) = (attached_id IS NULL)",
            name=op.f("ck_media_attached_together"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media")),
        sa.UniqueConstraint(
            "owner_id", "idempotency_key", name="uq_media_owner_id_idempotency_key"
        ),
    )
    op.create_index(
        "ix_media_due",
        "media",
        ["next_attempt_at"],
        postgresql_where=sa.text("status = 'uploaded'"),
    )
    op.create_index(
        "ix_media_expires_at",
        "media",
        ["expires_at"],
        postgresql_where=sa.text("expires_at IS NOT NULL"),
    )
    op.create_index("ix_media_owner_id_purpose", "media", ["owner_id", "purpose"])
    op.create_index("ix_media_attached", "media", ["attached_type", "attached_id"])
    op.create_index("ix_media_status_updated_at", "media", ["status", "updated_at"])

    # Every existing photo becomes a ready media item that points at its current file. No file
    # moves. Only `large` is known; width, height and the smaller versions come later (M2).
    op.add_column("tour_images", sa.Column("media_id", sa.Uuid(), nullable=True))
    bind = op.get_bind()
    photos = bind.execute(
        sa.text("""
            SELECT i.id, i.tour_id, i.storage_key, i.created_at, p.user_id
            FROM tour_images AS i
            JOIN tours AS t ON t.id = i.tour_id
            JOIN provider_profiles AS p ON p.id = t.provider_id
            ORDER BY i.created_at, i.id
        """)
    ).all()
    for photo in photos:
        media_id = uuid7()
        bind.execute(
            sa.text("""
                INSERT INTO media (id, owner_id, purpose, visibility, status, declared_type,
                                   content_type, variants, attached_type, attached_id,
                                   attached_at, created_at, updated_at)
                VALUES (:id, :owner, 'tour_photo', 'public', 'ready', 'image/webp',
                        'image/webp', jsonb_build_object('large', jsonb_build_object('key', CAST(:key AS text))),
                        'tour', :tour, :at, :at, now())
            """),
            {
                "id": media_id,
                "owner": photo.user_id,
                "key": photo.storage_key,
                "tour": photo.tour_id,
                "at": photo.created_at,
            },
        )
        bind.execute(
            sa.text("UPDATE tour_images SET media_id = :m WHERE id = :i"),
            {"m": media_id, "i": photo.id},
        )
    op.alter_column("tour_images", "media_id", nullable=False)
    op.create_unique_constraint(op.f("uq_tour_images_media_id"), "tour_images", ["media_id"])
    op.create_foreign_key(
        op.f("fk_tour_images_media_id_media"),
        "tour_images",
        "media",
        ["media_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    # New photos have no key of their own: their files are the media service's.
    op.alter_column("tour_images", "storage_key", existing_type=sa.String(255), nullable=True)


def downgrade() -> None:
    # Photos added since have no key: give them their large version's, so nothing is lost.
    op.execute("""
        UPDATE tour_images AS i SET storage_key = m.variants->'large'->>'key'
        FROM media AS m
        WHERE m.id = i.media_id AND i.storage_key IS NULL
    """)
    op.execute("DELETE FROM tour_images WHERE storage_key IS NULL")
    op.alter_column("tour_images", "storage_key", existing_type=sa.String(255), nullable=False)
    op.drop_constraint(op.f("fk_tour_images_media_id_media"), "tour_images", type_="foreignkey")
    op.drop_constraint(op.f("uq_tour_images_media_id"), "tour_images", type_="unique")
    op.drop_column("tour_images", "media_id")
    op.drop_table("media")
