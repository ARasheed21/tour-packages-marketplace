"""Price suggestions and what providers did with them. A price itself lives in the tours module."""

import datetime as dt
import uuid
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPkMixin


class SuggestionStatus(StrEnum):
    open = "open"
    used = "used"
    dismissed = "dismissed"
    expired = "expired"  # nobody answered in time, or a newer one took its place


class DismissReason(StrEnum):
    too_high = "too_high"
    too_low = "too_low"
    wrong_time = "wrong_time"
    other = "other"


def _known(column: str, values: type[StrEnum]) -> str:
    return f"{column} IN ({', '.join(f"'{value}'" for value in values)})"


class PriceSuggestion(UUIDPkMixin, Base):
    """One suggested price for one date, with what it was based on. It holds nothing about
    travelers, and of other providers only the middle of their public prices."""

    __tablename__ = "price_suggestions"

    tour_id: Mapped[uuid.UUID]
    tour_date_id: Mapped[uuid.UUID]
    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("provider_profiles.id", ondelete="CASCADE"), index=True
    )
    current_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    suggested_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(CHAR(3))
    reasons: Mapped[list[dict[str, str]]] = mapped_column(JSONB)  # code, percent, message
    evidence: Mapped[str] = mapped_column(String(10))
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB)  # pricing_config.TourFacts
    engine_version: Mapped[str] = mapped_column(String(20))
    policy_version: Mapped[str] = mapped_column(String(20))
    status: Mapped[SuggestionStatus] = mapped_column(String(10), default=SuggestionStatus.open)
    dismiss_reason: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[dt.datetime]
    answered_at: Mapped[dt.datetime | None]
    expires_at: Mapped[dt.datetime]

    __table_args__ = (
        ForeignKeyConstraint(
            ["tour_date_id", "tour_id"],
            ["tour_dates.id", "tour_dates.tour_id"],
            name="fk_price_suggestions_date_of_tour",
            ondelete="CASCADE",
        ),
        CheckConstraint("current_price > 0 AND suggested_price > 0", name="prices_positive"),
        CheckConstraint("suggested_price <> current_price", name="price_differs"),
        CheckConstraint(_known("status", SuggestionStatus), name="status_known"),
        CheckConstraint("evidence IN ('good', 'limited')", name="evidence_known"),
        CheckConstraint(_known("dismiss_reason", DismissReason), name="dismiss_reason_known"),
        CheckConstraint(
            "dismiss_reason IS NULL OR status = 'dismissed'", name="reason_only_dismissed"
        ),
        CheckConstraint(
            "(status IN ('used', 'dismissed')) = (answered_at IS NOT NULL)",
            name="answered_has_date",
        ),
        Index(
            "uq_price_suggestions_open",
            "tour_date_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        Index("ix_price_suggestions_tour_date_id_answered_at", "tour_date_id", "answered_at"),
        Index(
            "ix_price_suggestions_expires_at",
            "expires_at",
            postgresql_where=text("status = 'open'"),
        ),
        Index("ix_price_suggestions_created_at", "created_at"),
        Index(
            "ix_price_suggestions_open_tour_id",
            "tour_id",
            postgresql_where=text("status = 'open'"),
        ),
    )


class PriceLowest(Base):
    """The lowest price a provider wants suggestions to go. Only they see it."""

    __tablename__ = "price_lowest"

    tour_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tours.id", ondelete="CASCADE"), primary_key=True
    )
    lowest_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))

    __table_args__ = (CheckConstraint("lowest_price > 0", name="price_positive"),)
