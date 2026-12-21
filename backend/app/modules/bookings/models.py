import datetime as dt
import uuid
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, TimestampMixin, UUIDPkMixin
from app.modules.reviews.models import Review
from app.modules.tours.models import Tour, TourDate
from app.modules.users.models import ProviderProfile, User

IDEMPOTENCY_CONSTRAINT = "uq_bookings_traveler_id_idempotency_key"


class BookingStatus(StrEnum):
    pending = "pending"
    accepted = "accepted"
    rejected = "rejected"
    cancelled = "cancelled"
    completed = "completed"
    expired = "expired"  # closed by the system: nobody answered in time
    no_show = "no_show"  # the traveler didn't come (phase B3)


class ExpiredReason(StrEnum):
    no_answer = "no_answer"  # the provider did not answer within the platform's limit
    date_passed = "date_passed"  # the tour started before anyone answered (phase B2)


class CompletedBy(StrEnum):
    """Who closed a booking after its tour: as completed, or as a no-show."""

    provider = "provider"
    admin = "admin"
    system = "system"  # completed automatically, some days after the tour ended


class Booking(UUIDPkMixin, TimestampMixin, Base):
    """A request for places on one tour date.

    The date's reserved_capacity counts the travelers of every booking that holds places
    (states.holds_places): not rejected, cancelled or expired."""

    __tablename__ = "bookings"

    tour_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tours.id"))
    tour_date_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tour_dates.id"), index=True)
    traveler_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    number_of_travelers: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))  # the price when booking
    total_price: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(CHAR(3), default="USD", server_default="USD")
    status: Mapped[BookingStatus] = mapped_column(
        Enum(BookingStatus, name="booking_status", values_callable=lambda e: [m.value for m in e]),
        default=BookingStatus.pending,
    )
    contact_name: Mapped[str] = mapped_column(String(120))
    contact_email: Mapped[str] = mapped_column(String(320))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    traveler_note: Mapped[str | None] = mapped_column(Text)
    provider_note: Mapped[str | None] = mapped_column(Text)
    cancelled_at: Mapped[dt.datetime | None]
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    expired_reason: Mapped[str | None] = mapped_column(String(20))
    # When and by whom the booking was closed after its tour (completed or no_show).
    completed_at: Mapped[dt.datetime | None]
    completed_by: Mapped[str | None] = mapped_column(String(10))
    # A traveler reported a problem: the booking doesn't complete by itself until an admin
    # has looked. The note is the traveler's own words, never copied into the audit log.
    completion_held_at: Mapped[dt.datetime | None]
    completion_hold_note: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(255))

    tour: Mapped[Tour] = relationship(lazy="raise")
    tour_date: Mapped[TourDate] = relationship(lazy="raise")
    traveler: Mapped[User] = relationship(lazy="raise")
    review: Mapped[Review | None] = relationship(lazy="raise", viewonly=True)

    @property
    def date(self) -> dt.date:
        return self.tour_date.date

    @property
    def starts_at(self) -> dt.datetime:
        return self.tour_date.starts_at

    @property
    def ends_at(self) -> dt.datetime:
        return self.tour_date.ends_at

    @property
    def start_time(self) -> dt.time:
        return self.tour_date.start_time

    @property
    def time_zone(self) -> str:
        return self.tour.time_zone or "UTC"

    @property
    def completion_held(self) -> bool:
        return self.completion_held_at is not None

    @property
    def provider(self) -> ProviderProfile:
        return self.tour.provider

    __table_args__ = (
        UniqueConstraint("traveler_id", "idempotency_key", name=IDEMPOTENCY_CONSTRAINT),
        CheckConstraint("number_of_travelers >= 1", name="travelers_positive"),
        CheckConstraint("currency = 'USD'", name="currency_usd"),
        CheckConstraint("total_price = unit_price * number_of_travelers", name="total_matches"),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="cancelled_has_date"
        ),
        CheckConstraint(
            "(status = 'expired') = (expired_reason IS NOT NULL)", name="expired_has_reason"
        ),
        CheckConstraint(
            "expired_reason IN ('no_answer', 'date_passed')", name="expired_reason_known"
        ),
        CheckConstraint(
            "(status IN ('completed', 'no_show')) = (completed_at IS NOT NULL)",
            name="closed_has_date",
        ),
        CheckConstraint(
            "completed_by IN ('provider', 'admin', 'system')", name="completed_by_known"
        ),
        Index("ix_bookings_traveler_id_id", "traveler_id", "id"),
        Index("ix_bookings_tour_id_id", "tour_id", "id"),
        Index(
            "ix_bookings_pending_created_at",
            "created_at",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_bookings_accepted_tour_date",
            "tour_date_id",
            postgresql_where=text("status = 'accepted'"),
        ),
    )
