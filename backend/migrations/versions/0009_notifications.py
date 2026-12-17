"""notifications

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-17 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Created once here; the tables below must not try to create them again.
_TYPES = {
    "CATEGORY": postgresql.ENUM(
        "account",
        "bookings",
        "tours",
        "reviews",
        "reminders",
        "announcements",
        name="notification_category",
        create_type=False,
    ),
    "CHANNEL": postgresql.ENUM(
        "email", "in_app", "sms", "push", name="notification_channel", create_type=False
    ),
    "PRIORITY": postgresql.ENUM(
        "high", "normal", "low", name="notification_priority", create_type=False
    ),
    "DELIVERY_STATUS": postgresql.ENUM(
        "pending",
        "sending",
        "sent",
        "failed",
        "dead",
        "skipped",
        name="delivery_status",
        create_type=False,
    ),
    "ATTEMPT_OUTCOME": postgresql.ENUM(
        "sent", "transient", "permanent", "quota", name="attempt_outcome", create_type=False
    ),
}
CATEGORY = _TYPES["CATEGORY"]
CHANNEL = _TYPES["CHANNEL"]
PRIORITY = _TYPES["PRIORITY"]
DELIVERY_STATUS = _TYPES["DELIVERY_STATUS"]
ATTEMPT_OUTCOME = _TYPES["ATTEMPT_OUTCOME"]


def upgrade() -> None:
    bind = op.get_bind()
    for enum in _TYPES.values():
        enum.create(bind, checkfirst=False)
    op.create_table(
        "notification_preferences",
        sa.Column("recipient_id", sa.Text(), nullable=False),
        sa.Column("category", CATEGORY, nullable=False),
        sa.Column("channel", CHANNEL, nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "recipient_id", "category", "channel", name=op.f("pk_notification_preferences")
        ),
    )
    op.create_table(
        "notifications",
        sa.Column("recipient_id", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("category", CATEGORY, nullable=False),
        sa.Column("priority", PRIORITY, nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("link", sa.Text(), nullable=True),
        sa.Column("in_app", sa.Boolean(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_event_id", sa.Uuid(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_notifications_idempotency_key")),
    )
    op.create_index(
        "ix_notifications_inbox",
        "notifications",
        ["recipient_id", sa.literal_column("created_at DESC"), sa.literal_column("id DESC")],
        unique=False,
        postgresql_where=sa.text("in_app"),
    )
    op.create_index(
        "ix_notifications_unread",
        "notifications",
        ["recipient_id"],
        unique=False,
        postgresql_where=sa.text("in_app AND read_at IS NULL"),
    )
    op.create_table(
        "notification_deliveries",
        sa.Column("notification_id", sa.Uuid(), nullable=False),
        sa.Column("channel", CHANNEL, nullable=False),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("status", DELIVERY_STATUS, nullable=False),
        sa.Column("skip_reason", sa.Text(), nullable=True),
        sa.Column("priority", PRIORITY, nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("provider_message_id", sa.Text(), nullable=True),
        sa.Column("last_error_code", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["notification_id"],
            ["notifications.id"],
            name=op.f("fk_notification_deliveries_notification_id_notifications"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_deliveries")),
        sa.UniqueConstraint(
            "notification_id", "channel", name=op.f("uq_notification_deliveries_notification_id")
        ),
    )
    op.create_index(
        "ix_notification_deliveries_address_created_at",
        "notification_deliveries",
        ["address", "created_at"],
        unique=False,
        postgresql_where=sa.text("channel = 'email'"),
    )
    op.create_index(
        "ix_notification_deliveries_due",
        "notification_deliveries",
        ["priority", "next_attempt_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('pending', 'failed', 'sending')"),
    )
    op.create_table(
        "notification_attempts",
        sa.Column("delivery_id", sa.Uuid(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", ATTEMPT_OUTCOME, nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["delivery_id"],
            ["notification_deliveries.id"],
            name=op.f("fk_notification_attempts_delivery_id_notification_deliveries"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_attempts")),
    )
    op.create_index(
        op.f("ix_notification_attempts_delivery_id"),
        "notification_attempts",
        ["delivery_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_notification_attempts_delivery_id"), table_name="notification_attempts")
    op.drop_table("notification_attempts")
    op.drop_index(
        "ix_notification_deliveries_due",
        table_name="notification_deliveries",
        postgresql_where=sa.text("status IN ('pending', 'failed', 'sending')"),
    )
    op.drop_index(
        "ix_notification_deliveries_address_created_at",
        table_name="notification_deliveries",
        postgresql_where=sa.text("channel = 'email'"),
    )
    op.drop_table("notification_deliveries")
    op.drop_index(
        "ix_notifications_unread",
        table_name="notifications",
        postgresql_where=sa.text("in_app AND read_at IS NULL"),
    )
    op.drop_index(
        "ix_notifications_inbox", table_name="notifications", postgresql_where=sa.text("in_app")
    )
    op.drop_table("notifications")
    op.drop_table("notification_preferences")
    bind = op.get_bind()
    for enum in _TYPES.values():
        enum.drop(bind, checkfirst=False)
