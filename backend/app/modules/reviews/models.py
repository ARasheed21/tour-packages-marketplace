import uuid
from enum import StrEnum

from sqlalchemy import CheckConstraint, Enum, ForeignKey, ForeignKeyConstraint, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, TimestampMixin, UUIDPkMixin
from app.modules.tours.models import Tour
from app.modules.users.models import User


class ReviewStatus(StrEnum):
    visible = "visible"
    hidden = "hidden"


class Review(UUIDPkMixin, TimestampMixin, Base):
    """What a traveler thought of a completed booking. Visible and confirmed ones make up the
    tour's rating."""

    __tablename__ = "reviews"

    booking_id: Mapped[uuid.UUID] = mapped_column(unique=True)
    tour_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tours.id"))
    traveler_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    rating: Mapped[int]
    comment: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ReviewStatus] = mapped_column(
        Enum(ReviewStatus, name="review_status", values_callable=lambda e: [m.value for m in e]),
        default=ReviewStatus.visible,
    )

    # The traveler paid online with real money, or signs in with Google. Only these reviews make up
    # the rating: anyone can open an account, also a provider who wants more stars.
    confirmed: Mapped[bool] = mapped_column(default=False, server_default=text("false"))

    tour: Mapped[Tour] = relationship(lazy="raise")
    traveler: Mapped[User] = relationship(lazy="raise")

    __table_args__ = (
        ForeignKeyConstraint(
            ["booking_id", "tour_id", "traveler_id"],
            ["bookings.id", "bookings.tour_id", "bookings.traveler_id"],
            name="fk_reviews_booking_of_traveler",
        ),
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_in_range"),
        Index("ix_reviews_tour_id_id", "tour_id", "id"),
    )
