import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, CIDR, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, CreatedAtMixin, UUIDPkMixin


class GatewayBlock(UUIDPkMixin, CreatedAtMixin, Base):
    """An address or network the API refuses (GW§6.4). Without `expires_at`, until removed."""

    __tablename__ = "gateway_blocks"

    network: Mapped[str] = mapped_column(CIDR, unique=True)
    reason: Mapped[str] = mapped_column(String(200))
    created_by: Mapped[uuid.UUID | None]  # None: the system (an automatic block)
    expires_at: Mapped[datetime | None]


class IdempotencyRecord(Base):
    """Written by the gateway's SqlIdempotencyStore (GW§6.8). Mapped here so the database and
    the models are checked against each other; the app never writes it through the ORM."""

    __tablename__ = "idempotency_records"
    __table_args__ = (CheckConstraint("state IN ('running', 'done')", name="state"),)

    principal: Mapped[str] = mapped_column(String(80), primary_key=True)
    scope: Mapped[str] = mapped_column(String(80), primary_key=True)
    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(10))
    status: Mapped[int | None] = mapped_column(SmallInteger)
    body: Mapped[Any | None] = mapped_column(JSONB)
    headers: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    locked_until: Mapped[datetime | None]
    created_at: Mapped[datetime]
    expires_at: Mapped[datetime] = mapped_column(index=True)


class RateLimitCounter(Base):
    """Rate-limit counts with RATE_LIMIT_STORE=postgres. Unlogged: losing them in a crash is
    fine, and writing them costs no WAL."""

    __tablename__ = "rate_limit_counters"
    __table_args__ = {"prefixes": ["UNLOGGED"]}

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    window_start: Mapped[datetime] = mapped_column(primary_key=True)
    count: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(index=True)


class ApiKey(UUIDPkMixin, CreatedAtMixin, Base):
    """A key for a machine (GW§7.5). Only its prefix and a hash of the whole key are kept."""

    __tablename__ = "api_keys"

    name: Mapped[str] = mapped_column(String(100))
    prefix: Mapped[str] = mapped_column(String(16), unique=True)
    key_hash: Mapped[str] = mapped_column(String(64))
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(40)))
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    rate_per_minute: Mapped[int | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    last_used_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
