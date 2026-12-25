import datetime as dt
import uuid
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, TimestampMixin, UUIDPkMixin
from app.modules.cancellation.terms import FALLBACK_TERMS, CancellationTerms
from app.modules.reviews.models import Review
from app.modules.tours.models import Tour, TourDate
from app.modules.users.models import ProviderProfile, User

IDEMPOTENCY_CONSTRAINT = "uq_bookings_traveler_id_idempotency_key"


class BookingStatus(StrEnum):
    pending = "pending"
    awaiting_payment = "awaiting_payment"  # accepted: the traveler has to pay online first
    accepted = "accepted"
    rejected = "rejected"
    cancelled = "cancelled"
    completed = "completed"
    expired = "expired"  # closed by the system: nobody answered in time
    no_show = "no_show"  # the traveler didn't come (phase B3)


class ExpiredReason(StrEnum):
    no_answer = "no_answer"  # the provider did not answer within the platform's limit
    date_passed = "date_passed"  # the tour started before anyone answered (phase B2)
    payment_timeout = "payment_timeout"  # accepted, but not paid in time


class CompletedBy(StrEnum):
    """Who closed a booking after its tour: as completed, or as a no-show."""

    provider = "provider"
    admin = "admin"
    system = "system"  # completed automatically, some days after the tour ended


class CancelledBy(StrEnum):
    traveler = "traveler"
    provider = "provider"
    admin = "admin"
    system = "system"  # the traveler's account was suspended


class Booking(UUIDPkMixin, TimestampMixin, Base):
    """A request for places on one tour date.

    The date's reserved_capacity counts the travelers of every booking that holds places
    (states.holds_places): not rejected, cancelled or expired."""

    __tablename__ = "bookings"

    tour_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tours.id"))
    tour_date_id: Mapped[uuid.UUID] = mapped_column(index=True)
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
    # Unknown (null) for some bookings cancelled before the policies.
    cancelled_by: Mapped[str | None] = mapped_column(String(10))
    # The tour's policy when the booking was made (cancellation.terms.CancellationTerms).
    # Bookings that were over before the policies existed have none.
    cancellation_terms: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # Our team moved the start after the booking was made: the traveler may leave for free.
    free_cancellation: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    # What cancelling or not coming costs. Null means unknown (before the policies), not zero.
    penalty_percent: Mapped[int | None] = mapped_column(SmallInteger)
    penalty_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    expired_reason: Mapped[str | None] = mapped_column(String(20))
    # Decided when the booking is made, and never changed: the traveler pays online once the
    # provider has accepted. The commission is the one of that moment.
    payment_required: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    payment_due_at: Mapped[dt.datetime | None]
    commission_percent: Mapped[int | None] = mapped_column(SmallInteger)
    # When and by whom the booking was closed after its tour (completed or no_show).
    completed_at: Mapped[dt.datetime | None]
    completed_by: Mapped[str | None] = mapped_column(String(10))
    # A traveler reported a problem: the booking doesn't complete by itself until an admin
    # has looked. The note is the traveler's own words, never copied into the audit log.
    completion_held_at: Mapped[dt.datetime | None]
    completion_hold_note: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(255))

    tour: Mapped[Tour] = relationship(lazy="raise")
    tour_date: Mapped[TourDate] = relationship(
        lazy="raise",
        primaryjoin=lambda: Booking.tour_date_id == TourDate.id,
        foreign_keys=lambda: Booking.tour_date_id,
    )
    traveler: Mapped[User] = relationship(lazy="raise")
    review: Mapped[Review | None] = relationship(
        lazy="raise",
        viewonly=True,
        primaryjoin=lambda: Booking.id == Review.booking_id,
        foreign_keys=lambda: Review.booking_id,
    )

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
    def terms(self) -> CancellationTerms:
        """What counts for an open booking."""
        if self.cancellation_terms is None:
            return FALLBACK_TERMS
        return CancellationTerms.model_validate(self.cancellation_terms)

    @property
    def completion_held(self) -> bool:
        return self.completion_held_at is not None

    @property
    def provider(self) -> ProviderProfile:
        return self.tour.provider

    __table_args__ = (
        UniqueConstraint("traveler_id", "idempotency_key", name=IDEMPOTENCY_CONSTRAINT),
        ForeignKeyConstraint(
            ["tour_date_id", "tour_id"],
            ["tour_dates.id", "tour_dates.tour_id"],
            name="fk_bookings_tour_date_of_tour",
        ),
        # For the reviews' foreign key: a review is of its booking's tour, by its traveler.
        UniqueConstraint("id", "tour_id", "traveler_id", name="uq_bookings_id_tour_id_traveler_id"),
        CheckConstraint("number_of_travelers >= 1", name="travelers_positive"),
        CheckConstraint("unit_price > 0", name="price_positive"),
        CheckConstraint("currency = 'USD'", name="currency_usd"),
        CheckConstraint("total_price = unit_price * number_of_travelers", name="total_matches"),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="cancelled_has_date"
        ),
        CheckConstraint(
            "(status = 'expired') = (expired_reason IS NOT NULL)", name="expired_has_reason"
        ),
        CheckConstraint(
            "expired_reason IN ('no_answer', 'date_passed', 'payment_timeout')",
            name="expired_reason_known",
        ),
        CheckConstraint(
            "status <> 'awaiting_payment' OR (payment_required AND payment_due_at IS NOT NULL)",
            name="awaiting_has_deadline",
        ),
        CheckConstraint("commission_percent BETWEEN 0 AND 100", name="commission_in_range"),
        CheckConstraint(
            "(status IN ('completed', 'no_show')) = (completed_at IS NOT NULL)",
            name="closed_has_date",
        ),
        CheckConstraint(
            "completed_by IN ('provider', 'admin', 'system')", name="completed_by_known"
        ),
        CheckConstraint(
            "cancelled_by IN ('traveler', 'provider', 'admin', 'system')", name="cancelled_by_known"
        ),
        CheckConstraint(
            "cancelled_by IS NULL OR status = 'cancelled'", name="cancelled_by_when_cancelled"
        ),
        CheckConstraint(
            "(penalty_percent IS NULL) = (penalty_amount IS NULL)", name="penalty_complete"
        ),
        CheckConstraint(
            "penalty_percent BETWEEN 0 AND 100 AND penalty_amount BETWEEN 0 AND total_price",
            name="penalty_in_range",
        ),
        CheckConstraint(
            "penalty_percent IS NULL OR status IN ('cancelled', 'no_show')",
            name="penalty_when_due",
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
        Index(
            "ix_bookings_awaiting_payment_due_at",
            "payment_due_at",
            postgresql_where=text("status = 'awaiting_payment'"),
        ),
    )
