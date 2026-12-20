import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.media import MediaStatus, Visibility
from app.core.db import Base, TimestampMixin, UUIDPkMixin

_STATUSES = ", ".join(f"'{s.value}'" for s in MediaStatus)
_VISIBILITIES = ", ".join(f"'{v.value}'" for v in Visibility)


class Media(UUIDPkMixin, TimestampMixin, Base):
    """One uploaded file and the versions made of it (M§7).

    The owner is a plain id: the module does not know the host's users (boundary)."""

    __tablename__ = "media"

    owner_id: Mapped[uuid.UUID]
    purpose: Mapped[str] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    filename: Mapped[str | None] = mapped_column(Text)  # sanitised, for document downloads
    declared_type: Mapped[str] = mapped_column(Text)  # what the client said
    declared_size: Mapped[int | None] = mapped_column(BigInteger)
    content_type: Mapped[str | None] = mapped_column(Text)  # what the file really was
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)  # stored: all variants together
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    checksum_sha256: Mapped[str | None] = mapped_column(Text)  # of the raw upload
    raw_key: Mapped[str | None] = mapped_column(Text)  # private store; cleared once processed
    # {"thumb": {"key": ..., "w": ..., "h": ..., "bytes": ...}, ...}; documents: {"file": ...}
    variants: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    attached_type: Mapped[str | None] = mapped_column(Text)
    attached_id: Mapped[uuid.UUID | None]
    attached_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    next_attempt_at: Mapped[datetime | None]
    error_code: Mapped[str | None] = mapped_column(Text)
    # pending: when the upload link is given up; ready and unattached: when it is removed.
    expires_at: Mapped[datetime | None]

    __table_args__ = (
        CheckConstraint(f"status IN ({_STATUSES})", name="status_known"),
        CheckConstraint(f"visibility IN ({_VISIBILITIES})", name="visibility_known"),
        CheckConstraint(
            "(attached_type IS NULL) = (attached_id IS NULL)", name="attached_together"
        ),
        UniqueConstraint("owner_id", "idempotency_key", name="uq_media_owner_id_idempotency_key"),
        Index(
            "ix_media_due",
            "next_attempt_at",
            postgresql_where=text("status = 'uploaded'"),
        ),
        Index("ix_media_expires_at", "expires_at", postgresql_where=text("expires_at IS NOT NULL")),
        Index("ix_media_owner_id_purpose", "owner_id", "purpose"),
        Index("ix_media_attached", "attached_type", "attached_id"),
        Index("ix_media_status_updated_at", "status", "updated_at"),
    )
