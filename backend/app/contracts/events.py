"""Domain event contracts (spec D§7). Stdlib and pydantic only."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class UnknownEvent(Exception):
    """The envelope's type or version is not one this code knows."""


class Recipient(BaseModel):
    user_id: UUID
    # A plain str: a stored address that fails today's validator must not block a business change.
    email: str = Field(json_schema_extra={"format": "email"})
    name: str
    locale: str = "en"


class BookingSummary(BaseModel):
    booking_id: UUID
    tour_id: UUID
    tour_title: str
    tour_date: date
    travelers: int
    total_price: Decimal  # serialised as a string, e.g. "150.00"


class ProviderApprovedData(BaseModel):
    provider_id: UUID
    business_name: str
    provider: Recipient


class ProviderRejectedData(BaseModel):
    provider_id: UUID
    business_name: str
    reason: str | None
    provider: Recipient


class TourApprovedData(BaseModel):
    tour_id: UUID
    tour_title: str
    provider: Recipient


class TourRejectedData(BaseModel):
    tour_id: UUID
    tour_title: str
    reason: str | None
    provider: Recipient


class BookingCreatedData(BaseModel):
    booking: BookingSummary
    provider: Recipient


class BookingAcceptedData(BaseModel):
    booking: BookingSummary
    note: str | None
    traveler: Recipient
    provider: Recipient


class BookingRejectedData(BaseModel):
    booking: BookingSummary
    note: str | None
    # no_answer is no longer emitted (unanswered requests are BookingExpired since phase B1).
    # It stays so that events already in the outbox still parse.
    cause: Literal["provider", "no_answer", "provider_unavailable"]
    traveler: Recipient
    provider: Recipient


class BookingExpiredData(BaseModel):
    """The system closed a request nobody answered in time. Its places are free again."""

    booking: BookingSummary
    reason: Literal["no_answer", "date_passed"]
    traveler: Recipient
    provider: Recipient


class BookingCancelledData(BaseModel):
    booking: BookingSummary
    reason: str | None
    cancelled_by: Literal["traveler", "provider", "admin", "system"]
    traveler: Recipient
    provider: Recipient


class BookingCompletedData(BaseModel):
    booking: BookingSummary
    traveler: Recipient
    provider: Recipient


class TourDateApproachingData(BaseModel):
    booking: BookingSummary
    starts_on: date
    traveler: Recipient
    provider: Recipient


class ReviewReminderDueData(BaseModel):
    booking: BookingSummary
    traveler: Recipient


class ReviewSubmittedData(BaseModel):
    review_id: UUID
    tour_id: UUID
    tour_title: str
    rating: int
    provider: Recipient


class AnnouncementPublishedData(BaseModel):
    announcement_id: UUID
    title: str
    body: str
    audience: Literal["all", "travelers", "providers"]


class Envelope(BaseModel):
    id: UUID
    type: str
    version: int = 1
    source: str = "tour-marketplace"
    occurred_at: datetime
    actor_id: UUID | None
    correlation_id: str | None
    dedupe_key: str | None
    data: dict[str, Any]


EVENT_TYPES: dict[str, type[BaseModel]] = {
    "ProviderApproved": ProviderApprovedData,
    "ProviderRejected": ProviderRejectedData,
    "TourApproved": TourApprovedData,
    "TourRejected": TourRejectedData,
    "BookingCreated": BookingCreatedData,
    "BookingAccepted": BookingAcceptedData,
    "BookingRejected": BookingRejectedData,
    "BookingExpired": BookingExpiredData,
    "BookingCancelled": BookingCancelledData,
    "BookingCompleted": BookingCompletedData,
    "TourDateApproaching": TourDateApproachingData,
    "ReviewReminderDue": ReviewReminderDueData,
    "ReviewSubmitted": ReviewSubmittedData,
    "AnnouncementPublished": AnnouncementPublishedData,
}

SUPPORTED_VERSIONS = frozenset({1})


def parse_data(envelope: Envelope) -> BaseModel:
    """Validate ``envelope.data`` against its event model.

    Raises UnknownEvent for an unknown type or unsupported version.
    """
    model = EVENT_TYPES.get(envelope.type)
    if model is None or envelope.version not in SUPPORTED_VERSIONS:
        raise UnknownEvent(f"{envelope.type} v{envelope.version}")
    return model.model_validate(envelope.data)
