import uuid
from typing import Any

from sqlalchemy import CheckConstraint, Index, String, Text, text
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, CreatedAtMixin, UUIDPkMixin


class AuditEvent(UUIDPkMixin, CreatedAtMixin, Base):
    """One entry of the audit log. Append-only: a trigger refuses every change (migration 0011),
    except in a transaction of the retention job."""

    __tablename__ = "audit_events"

    actor_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    actor_type: Mapped[str] = mapped_column(Text, server_default=text("'user'"))
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[uuid.UUID | None]  # none for platform settings
    changes: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    reason: Mapped[str | None] = mapped_column(Text)  # a code
    note: Mapped[str | None] = mapped_column(Text)  # what an admin typed
    metadata_: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB(none_as_null=True))
    source: Mapped[str] = mapped_column(Text, server_default=text("'tour-marketplace'"))
    ip_address: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(String(200))
    request_id: Mapped[str | None] = mapped_column(String(80))

    __table_args__ = (
        CheckConstraint("actor_type IN ('user', 'system', 'service')", name="actor_type_known"),
        Index("ix_audit_events_entity", "entity_type", "entity_id"),
        Index("ix_audit_events_created_at", "created_at"),
        Index("ix_audit_events_action_created", "action", "created_at"),
        Index(
            "ix_audit_events_ip_created",
            "created_at",
            postgresql_where=text("ip_address IS NOT NULL"),
        ),
    )
