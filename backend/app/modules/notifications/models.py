"""The notification service's own tables (spec D§8.1). No foreign key leaves the module:
`recipient_id` is an external id the service never joins."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Enum, ForeignKey, Index, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.notifications import Category, Channel, Priority
from app.core.db import Base, CreatedAtMixin, TimestampMixin, UUIDPkMixin


class DeliveryStatus(StrEnum):
    pending = "pending"
    sending = "sending"
    sent = "sent"
    failed = "failed"
    dead = "dead"
    skipped = "skipped"


class AttemptOutcome(StrEnum):
    sent = "sent"
    transient = "transient"
    permanent = "permanent"
    quota = "quota"


def _values(e: type[StrEnum]) -> list[str]:
    return [m.value for m in e]


CATEGORY = Enum(Category, name="notification_category", values_callable=_values)
CHANNEL = Enum(Channel, name="notification_channel", values_callable=_values)
# Stored by name, in declaration order, so ORDER BY priority puts high first.
PRIORITY = Enum(Priority, name="notification_priority")
DELIVERY_STATUS = Enum(DeliveryStatus, name="delivery_status", values_callable=_values)
ATTEMPT_OUTCOME = Enum(AttemptOutcome, name="attempt_outcome", values_callable=_values)


class Notification(UUIDPkMixin, CreatedAtMixin, Base):
    """One message to one person: the inbox item when it has an in-app part."""

    __tablename__ = "notifications"
    __table_args__ = (
        Index(
            "ix_notifications_inbox",
            "recipient_id",
            text("created_at DESC"),
            text("id DESC"),
            postgresql_where=text("in_app"),
        ),
        Index(
            "ix_notifications_unread",
            "recipient_id",
            postgresql_where=text("in_app AND read_at IS NULL"),
        ),
    )

    recipient_id: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text)
    category: Mapped[Category] = mapped_column(CATEGORY)
    priority: Mapped[Priority] = mapped_column(PRIORITY)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(Text)
    in_app: Mapped[bool]
    read_at: Mapped[datetime | None]
    source_event_id: Mapped[uuid.UUID | None]
    idempotency_key: Mapped[str] = mapped_column(Text, unique=True)
    request_hash: Mapped[str | None] = mapped_column(Text)


class NotificationDelivery(UUIDPkMixin, TimestampMixin, Base):
    """One channel of one notification. Texts are rendered at ingest, so sending needs no
    templates."""

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        UniqueConstraint("notification_id", "channel"),
        Index(
            "ix_notification_deliveries_due",
            "priority",
            "next_attempt_at",
            postgresql_where=text("status IN ('pending', 'failed', 'sending')"),
        ),
        # For the daily cap: emails to one address since midnight.
        Index(
            "ix_notification_deliveries_address_created_at",
            "address",
            "created_at",
            postgresql_where=text("channel = 'email'"),
        ),
    )

    notification_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("notifications.id", ondelete="CASCADE")
    )
    channel: Mapped[Channel] = mapped_column(CHANNEL)
    address: Mapped[str | None] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[DeliveryStatus] = mapped_column(DELIVERY_STATUS)
    skip_reason: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[Priority] = mapped_column(PRIORITY)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    lease_until: Mapped[datetime | None]
    provider: Mapped[str | None] = mapped_column(Text)
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    last_error_code: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None]


class NotificationAttempt(UUIDPkMixin, Base):
    """One try of one provider. Never holds the address or the body."""

    __tablename__ = "notification_attempts"

    delivery_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("notification_deliveries.id", ondelete="CASCADE"), index=True
    )
    attempt: Mapped[int]
    provider: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime]
    outcome: Mapped[AttemptOutcome] = mapped_column(ATTEMPT_OUTCOME)
    error_code: Mapped[str | None] = mapped_column(Text)


class NotificationPreference(Base):
    """A missing row means the category's default (D§8.4). Written from N3 on."""

    __tablename__ = "notification_preferences"

    recipient_id: Mapped[str] = mapped_column(Text, primary_key=True)
    category: Mapped[Category] = mapped_column(CATEGORY, primary_key=True)
    channel: Mapped[Channel] = mapped_column(CHANNEL, primary_key=True)
    enabled: Mapped[bool]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
