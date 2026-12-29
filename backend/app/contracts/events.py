"""Domain event contracts (spec D§7). Stdlib and pydantic only."""

from datetime import date, datetime, time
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
    tour_date: date  # local, in time_zone
    travelers: int
    total_price: Decimal  # serialised as a string, e.g. "150.00"
    # Since booking fixes B2. Optional, so that events queued before still parse.
    starts_at: datetime | None = None
    start_time: time | None = None  # local
    time_zone: str | None = None  # IANA, such as Africa/Cairo


class ProviderApprovedData(BaseModel):
    provider_id: UUID
    business_name: str
    provider: Recipient


class ProviderRejectedData(BaseModel):
    provider_id: UUID
    business_name: str
    reason: str | None
    provider: Recipient


class PayoutDetailsChangedData(BaseModel):
    """The bank account a provider is paid to is another one now. Never more of it than this."""

    provider_id: UUID
    last4: str
    paused_until: datetime
    provider: Recipient


class _PayoutData(BaseModel):
    """A payout that was sent. Never more of the bank account than its end."""

    payout_id: UUID
    provider_id: UUID
    payout_number: str
    payout_total: Decimal
    payout_currency: str
    bookings: int
    transfer_date: date
    last4: str | None
    test: bool  # no real money
    provider: Recipient


class PayoutIssuedData(_PayoutData):
    """The money is on its way to the provider, and there is a receipt."""


class PayoutCancelledData(_PayoutData):
    """The receipt doesn't count any more. Its bookings are ready to be paid out again."""

    reason: str | None


class PayoutUnansweredData(_PayoutData):
    """A week later, the provider hasn't said whether it arrived."""


class PayoutProblemReportedData(_PayoutData):
    """The provider says that something is wrong. Without their words: admins read them on the
    payout."""

    business_name: str


class PayoutProblemSolvedData(_PayoutData):
    """Our team looked at it, and the receipt stays."""

    note: str | None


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
    # Places left on the date just before this request. None in events queued before analytics.
    seats_before: int | None = None


class BookingAwaitingPaymentData(BaseModel):
    """The provider accepted a booking that is paid online: the traveler has to pay until then."""

    booking: BookingSummary
    note: str | None
    pay_until: datetime
    traveler: Recipient
    provider: Recipient


class BookingAcceptedData(BaseModel):
    """The booking is certain: accepted, and paid if it is paid online."""

    booking: BookingSummary
    note: str | None
    # Since payments PY1. What the traveler paid, in the currency that was charged.
    paid_online: bool = False
    paid_amount: Decimal | None = None
    paid_currency: str | None = None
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
    """The system closed a request nobody answered, or an accepted booking nobody paid
    (payment_timeout), in time. Its places are free again."""

    booking: BookingSummary
    reason: Literal["no_answer", "date_passed", "payment_timeout"]
    traveler: Recipient
    provider: Recipient


class BookingCancelledData(BaseModel):
    booking: BookingSummary
    reason: str | None
    cancelled_by: Literal["traveler", "provider", "admin", "system"]
    # Under the booking's cancellation policy. None in events queued before policies existed.
    penalty_percent: int | None = None
    penalty_amount: Decimal | None = None
    # The slug of the tour's destination, to look for another tour there. None in older events.
    destination: str | None = None
    # It was paid online. Since payments PY2, with what goes back to the traveler: none when the
    # penalty takes all of it, and in events queued before.
    paid_online: bool = False
    refund_amount: Decimal | None = None
    refund_currency: str | None = None
    traveler: Recipient
    provider: Recipient


class BookingRefundStartedData(BaseModel):
    """Money goes back to the traveler. Not for a cancellation: BookingCancelled says it."""

    booking: BookingSummary
    refund_amount: Decimal
    refund_currency: str
    refund_reason: Literal["cancelled", "paid_late", "paid_twice", "admin"]
    traveler: Recipient


class BookingRefundedData(BaseModel):
    """The payment company has sent the money back."""

    booking: BookingSummary
    refund_amount: Decimal
    refund_currency: str
    refund_reason: Literal["cancelled", "paid_late", "paid_twice", "admin"]
    traveler: Recipient


class BookingCompletedData(BaseModel):
    booking: BookingSummary
    # Since B3. None in events queued before.
    completed_by: Literal["provider", "admin", "system"] | None = None
    traveler: Recipient
    provider: Recipient


class BookingNoShowData(BaseModel):
    """The traveler didn't come, says the provider or an admin."""

    booking: BookingSummary
    marked_by: Literal["provider", "admin"]
    penalty_percent: int | None = None
    penalty_amount: Decimal | None = None
    paid_online: bool = False
    traveler: Recipient
    provider: Recipient


class BookingCompletionDueData(BaseModel):
    """The tour has ended: the booking completes by itself at auto_complete_at."""

    booking: BookingSummary
    auto_complete_at: datetime
    provider: Recipient


class BookingProblemReportedData(BaseModel):
    """A traveler reported a problem, so the booking doesn't complete by itself. Without the
    traveler's words: they may hold personal details, and admins read them on the booking."""

    booking: BookingSummary
    traveler: Recipient
    provider: Recipient


class TourDateApproachingData(BaseModel):
    booking: BookingSummary
    starts_on: date
    starts_at: datetime | None = None  # since B2
    traveler: Recipient
    provider: Recipient


class TourTimeChangedData(BaseModel):
    """An admin moved the start of a date that has bookings. `booking` has the new times."""

    booking: BookingSummary
    old_starts_at: datetime
    new_starts_at: datetime
    traveler: Recipient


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
    # Where the request that caused it is in the traces (a W3C traceparent). Optional: events saved
    # before 2027 have none, and so does everything while traces are off.
    trace_parent: str | None = None
    data: dict[str, Any]


EVENT_TYPES: dict[str, type[BaseModel]] = {
    "ProviderApproved": ProviderApprovedData,
    "ProviderRejected": ProviderRejectedData,
    "PayoutDetailsChanged": PayoutDetailsChangedData,
    "PayoutIssued": PayoutIssuedData,
    "PayoutCancelled": PayoutCancelledData,
    "PayoutUnanswered": PayoutUnansweredData,
    "PayoutProblemReported": PayoutProblemReportedData,
    "PayoutProblemSolved": PayoutProblemSolvedData,
    "TourApproved": TourApprovedData,
    "TourRejected": TourRejectedData,
    "BookingCreated": BookingCreatedData,
    "BookingAwaitingPayment": BookingAwaitingPaymentData,
    "BookingAccepted": BookingAcceptedData,
    "BookingRejected": BookingRejectedData,
    "BookingExpired": BookingExpiredData,
    "BookingCancelled": BookingCancelledData,
    "BookingRefundStarted": BookingRefundStartedData,
    "BookingRefunded": BookingRefundedData,
    "BookingCompleted": BookingCompletedData,
    "BookingNoShow": BookingNoShowData,
    "BookingCompletionDue": BookingCompletionDueData,
    "BookingProblemReported": BookingProblemReportedData,
    "TourDateApproaching": TourDateApproachingData,
    "TourTimeChanged": TourTimeChangedData,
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
