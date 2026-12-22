"""The service's tables (N§8). No foreign keys to the project's tables, so the module can move."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import CHAR, Index, LargeBinary, Numeric, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class AnalyticsEvent(Base):
    """One raw event. Never an address, a browser, an account, an email or typed text."""

    __tablename__ = "analytics_events"
    __table_args__ = (Index("ix_analytics_events_day_name", "day", "name"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)  # the browser's, so it may retry
    day: Mapped[date]  # UTC, of occurred_at
    name: Mapped[str] = mapped_column(String(40))
    occurred_at: Mapped[datetime]
    source: Mapped[str] = mapped_column(String(6))
    visit: Mapped[bytes | None] = mapped_column(LargeBinary)  # none for the server's events
    owner_id: Mapped[uuid.UUID | None]
    subject_id: Mapped[uuid.UUID | None]
    country: Mapped[str | None] = mapped_column(CHAR(2))
    device: Mapped[str | None] = mapped_column(String(10))
    channel: Mapped[str | None] = mapped_column(String(10))
    props: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))


class AnalyticsRollup(Base):
    """One daily total. `key` is a hash of the owner, the subject and the dimensions."""

    __tablename__ = "analytics_rollups"
    __table_args__ = (
        Index("ix_analytics_rollups_owner", "rollup", "owner_id", "day"),
        Index("ix_analytics_rollups_subject", "rollup", "subject_id", "day"),
    )

    day: Mapped[date] = mapped_column(primary_key=True)
    rollup: Mapped[str] = mapped_column(String(40), primary_key=True)
    event: Mapped[str] = mapped_column(String(40), primary_key=True)
    key: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    owner_id: Mapped[uuid.UUID | None]
    subject_id: Mapped[uuid.UUID | None]
    dims: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    events: Mapped[int]
    visits: Mapped[int]
    value: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))


class AnalyticsHistory(Base):
    """What was on offer from when to when. The row without `valid_to` is how it is now."""

    __tablename__ = "analytics_history"
    __table_args__ = (
        Index(
            "uq_analytics_history_current",
            "kind",
            "item_id",
            unique=True,
            postgresql_where=text("valid_to IS NULL"),
        ),
        Index("ix_analytics_history_subject", "kind", "subject_id", "valid_from"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    subject_id: Mapped[uuid.UUID]
    item_id: Mapped[uuid.UUID]
    owner_id: Mapped[uuid.UUID]
    values: Mapped[dict[str, Any]] = mapped_column(JSONB)
    valid_from: Mapped[datetime]
    valid_to: Mapped[datetime | None]


class AnalyticsDay(Base):
    """How far a day's totals are. Closed: final, and only then may its raw events go."""

    __tablename__ = "analytics_days"

    day: Mapped[date] = mapped_column(primary_key=True)
    rolled_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]
    purged_at: Mapped[datetime | None]
    events: Mapped[int]


class AnalyticsSalt(Base):
    """The random secret of one day's visit codes. Deleted soon after the day ended."""

    __tablename__ = "analytics_salts"

    day: Mapped[date] = mapped_column(primary_key=True)
    salt: Mapped[bytes] = mapped_column(LargeBinary)


class AnalyticsCursor(Base):
    """Where a history comparison that hit its limit goes on. Usually empty."""

    __tablename__ = "analytics_cursors"

    kind: Mapped[str] = mapped_column(String(40), primary_key=True)
    after: Mapped[uuid.UUID]


class AnalyticsDrop(Base):
    """How many events of a day were not stored, by reason. `day` is when they arrived."""

    __tablename__ = "analytics_drops"

    day: Mapped[date] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(6), primary_key=True)
    reason: Mapped[str] = mapped_column(String(20), primary_key=True)
    events: Mapped[int]
