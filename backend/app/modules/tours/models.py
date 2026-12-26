import datetime as dt
import uuid
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, CreatedAtMixin, TimestampMixin, UUIDPkMixin
from app.modules.cancellation.models import CancellationPolicy
from app.modules.cancellation.terms import FALLBACK_TERMS, CancellationTerms
from app.modules.catalog.models import Category, Destination
from app.modules.users.models import ProviderProfile


class TourStatus(StrEnum):
    draft = "draft"
    pending_review = "pending_review"
    published = "published"
    rejected = "rejected"
    unpublished = "unpublished"
    hidden = "hidden"
    archived = "archived"


class TourDateStatus(StrEnum):
    open = "open"
    closed = "closed"


def _pg_enum(enum_cls: type[StrEnum], name: str) -> Enum:
    return Enum(enum_cls, name=name, values_callable=lambda e: [m.value for m in e])


# The columns a tour must have before anyone outside the provider sees it.
REQUIRED_FOR_REVIEW = (
    "short_description",
    "description",
    "category_id",
    "destination_id",
    "duration_days",
    "price_per_person",
    "max_group_size",
    "meeting_point",
    "time_zone",
    "cancellation_policy_id",
)


class Tour(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "tours"

    provider_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("provider_profiles.id"))
    category_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("categories.id"), index=True)
    destination_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("destinations.id"), index=True
    )
    title: Mapped[str] = mapped_column(String(160))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    short_description: Mapped[str | None] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    duration_days: Mapped[int | None]
    # What a date without a price of its own costs. tours/pricing.py answers what a traveler pays.
    price_per_person: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    # The lowest price that can be booked, for the public list. Kept right by tours/pricing.py.
    from_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(CHAR(3), default="USD", server_default="USD")
    max_group_size: Mapped[int | None]
    meeting_point: Mapped[str | None] = mapped_column(String(500))
    included_items: Mapped[list[str]] = mapped_column(
        ARRAY(Text), default=list, server_default=text("'{}'")
    )
    excluded_items: Mapped[list[str]] = mapped_column(
        ARRAY(Text), default=list, server_default=text("'{}'")
    )
    # Every new tour starts with the default. Needed for review, like the other facts above.
    cancellation_policy_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cancellation_policies.id"), index=True
    )
    # IANA name, such as Africa/Cairo. Every date of the tour starts in this zone (B§4.1).
    time_zone: Mapped[str | None] = mapped_column(String(64))
    # What a new date starts at unless it says otherwise; 09:00 when not set.
    default_start_time: Mapped[dt.time | None]
    status: Mapped[TourStatus] = mapped_column(
        _pg_enum(TourStatus, "tour_status"), default=TourStatus.draft
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    is_featured: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    # Denormalized so the public list can sort on them; reviews and bookings maintain them.
    average_rating: Mapped[Decimal] = mapped_column(
        Numeric(3, 2), default=Decimal("0"), server_default=text("0")
    )
    review_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    booking_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    published_at: Mapped[dt.datetime | None]
    submitted_at: Mapped[dt.datetime | None]  # the last time it was sent for review

    provider: Mapped[ProviderProfile] = relationship(lazy="raise")
    policy: Mapped[CancellationPolicy | None] = relationship(lazy="raise")
    category: Mapped[Category | None] = relationship(lazy="raise")
    destination: Mapped[Destination | None] = relationship(lazy="raise")
    images: Mapped[list["TourImage"]] = relationship(
        lazy="raise",
        order_by="(TourImage.sort_order, TourImage.id)",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    # Read them with tours/features.py.
    features: Mapped[list["TourFeature"]] = relationship(
        lazy="raise", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def cancellation_terms(self) -> CancellationTerms:
        return self.policy.terms if self.policy is not None else FALLBACK_TERMS

    __table_args__ = (
        CheckConstraint("currency = 'USD'", name="currency_usd"),
        CheckConstraint("price_per_person > 0", name="price_positive"),
        CheckConstraint("duration_days >= 1", name="duration_positive"),
        CheckConstraint("max_group_size >= 1", name="group_size_positive"),
        CheckConstraint(
            "status NOT IN ('pending_review', 'published') OR ("
            + " AND ".join(f"{column} IS NOT NULL" for column in REQUIRED_FOR_REVIEW)
            + ")",
            name="complete_for_review",
        ),
        CheckConstraint(
            "status <> 'published' OR published_at IS NOT NULL", name="published_has_date"
        ),
        Index("ix_tours_provider_id_id", "provider_id", "id"),
        Index("ix_tours_status_published_at", "status", "published_at", "id"),
        Index(
            "ix_tours_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
    )


class TourImage(UUIDPkMixin, CreatedAtMixin, Base):
    __tablename__ = "tour_images"

    tour_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tours.id", ondelete="CASCADE"), index=True
    )
    # The photo itself (app.modules.media). One media item belongs to one tour image.
    media_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media.id", ondelete="RESTRICT"), unique=True
    )
    alt_text: Mapped[str | None] = mapped_column(String(200))
    sort_order: Mapped[int]


class TourFeature(Base):
    """The provider's answer about one feature of app/tour_features.py. No row: not answered."""

    __tablename__ = "tour_features"

    tour_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tours.id", ondelete="CASCADE"), primary_key=True
    )
    # No check of the keys here, so that a new feature needs no migration.
    feature: Mapped[str] = mapped_column(String(40), primary_key=True)
    offered: Mapped[bool]

    __table_args__ = (
        Index("ix_tour_features_feature_offered_tour_id", "feature", "offered", "tour_id"),
    )


class TourDate(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "tour_dates"

    tour_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tours.id", ondelete="CASCADE"))
    date: Mapped[dt.date]  # local, in the tour's time zone
    start_time: Mapped[dt.time]  # local
    # Derived from the three above by tours.times.tour_times(); every rule uses these.
    starts_at: Mapped[dt.datetime] = mapped_column(index=True)
    ends_at: Mapped[dt.datetime]
    price_per_person: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))  # None: the tour's
    capacity: Mapped[int]
    reserved_capacity: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    status: Mapped[TourDateStatus] = mapped_column(
        _pg_enum(TourDateStatus, "tour_date_status"), default=TourDateStatus.open
    )

    @property
    def available_capacity(self) -> int:
        return self.capacity - self.reserved_capacity

    __table_args__ = (
        UniqueConstraint("tour_id", "date", name="uq_tour_dates_tour_id_date"),
        # For the bookings' foreign key, which checks that the date is one of the booking's tour.
        UniqueConstraint("id", "tour_id", name="uq_tour_dates_id_tour_id"),
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
        CheckConstraint("price_per_person > 0", name="price_positive"),
        CheckConstraint("capacity >= 1", name="capacity_positive"),
        CheckConstraint(
            "reserved_capacity >= 0 AND reserved_capacity <= capacity", name="reserved_in_range"
        ),
    )


class PriceChange(UUIDPkMixin, Base):
    """Who changed which price, and when. Without a date it is the tour's price, and an empty
    price means none: of a date, that it costs what the tour costs."""

    __tablename__ = "price_changes"

    tour_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tours.id", ondelete="CASCADE"))
    tour_date_id: Mapped[uuid.UUID | None]
    old_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    new_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # The price suggestion the provider used, if any (app/modules/pricing).
    suggestion_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("price_suggestions.id", ondelete="SET NULL"), index=True
    )
    # The moment of the change, under the tour's lock. now() is when the transaction began: of two
    # that overlap, the later change could get the earlier time.
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.clock_timestamp())

    __table_args__ = (
        ForeignKeyConstraint(
            ["tour_date_id", "tour_id"],
            ["tour_dates.id", "tour_dates.tour_id"],
            name="fk_price_changes_date_of_tour",
            ondelete="CASCADE",
        ),
        Index("ix_price_changes_tour_id_created_at", "tour_id", "created_at"),
        Index("ix_price_changes_tour_date_id_created_at", "tour_date_id", "created_at"),
    )
