import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import Discriminator, EmailStr, Field, StringConstraints, Tag

from app.core.schemas import LocalTime, Name, Phone, RequestModel, ResponseModel
from app.modules.bookings.models import Booking, BookingStatus, CompletedBy, ExpiredReason
from app.modules.bookings.states import auto_complete_at, cancellation_deadline
from app.modules.reviews.schemas import ReviewOut
from app.modules.settings.schemas import PlatformSettings

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class BookingCreate(RequestModel):
    """Ask for places on one date of a tour. They are held until the provider answers."""

    tour_id: uuid.UUID
    tour_date_id: uuid.UUID
    number_of_travelers: Annotated[int, Field(ge=1, le=1000)]
    contact_name: Name
    contact_email: EmailStr
    contact_phone: Phone | None = None
    traveler_note: Note | None = None


class BookingTourRef(ResponseModel):
    id: uuid.UUID
    title: str
    slug: str


class BookingProviderRef(ResponseModel):
    id: uuid.UUID
    business_name: str


class TravelerProviderRef(BookingProviderRef):
    """Email and phone are null unless the platform shows them for this booking."""

    contact_email: str | None
    phone: str | None


class _BookingBase(ResponseModel):
    id: uuid.UUID
    status: BookingStatus
    tour: BookingTourRef
    tour_date_id: uuid.UUID
    date: dt.date = Field(description="The tour's first day, local in `time_zone`.")
    start_time: LocalTime
    starts_at: datetime = Field(description="When the tour starts, in UTC.")
    ends_at: datetime = Field(description="Local midnight after the tour's last day, in UTC.")
    time_zone: str = Field(description="The tour's IANA time zone, such as `Africa/Cairo`.")
    number_of_travelers: int
    unit_price: Decimal
    total_price: Decimal
    currency: str
    contact_name: str
    traveler_note: str | None
    provider_note: str | None
    cancelled_at: datetime | None
    cancellation_reason: str | None
    expired_reason: ExpiredReason | None = Field(
        description="Why the platform closed the request, when the status is expired: "
        "no_answer (the provider did not answer in time) or date_passed (the tour started first)."
    )
    completed_at: datetime | None = Field(
        description="When the booking was closed after its tour, as completed or as a no-show."
    )
    completed_by: CompletedBy | None = Field(
        description="Who closed it: the provider, an admin, or the system (automatically)."
    )
    completion_held: bool = Field(
        description="The traveler reported a problem: the booking doesn't complete by itself, "
        "and our team decides."
    )
    auto_complete_at: datetime | None = Field(
        default=None,
        description="When an accepted booking completes by itself, unless the provider marks "
        "a no-show or the traveler reports a problem first. Null otherwise. The scheduled job "
        "runs every few hours, so it happens on or soon after this moment.",
    )
    created_at: datetime
    updated_at: datetime

    def _with_auto_complete(self, booking: Booking, settings: PlatformSettings) -> Self:
        if booking.status is BookingStatus.accepted and not booking.completion_held:
            self.auto_complete_at = auto_complete_at(
                booking.ends_at, settings.auto_complete_after_days
            )
        return self


CONTACT_STATUSES = (BookingStatus.accepted, BookingStatus.completed, BookingStatus.no_show)


def _answer_due_at(booking: Booking, settings: PlatformSettings) -> datetime | None:
    """Until when a pending request can be accepted. None once it is answered."""
    if booking.status is not BookingStatus.pending:
        return None
    expires = booking.created_at + dt.timedelta(hours=settings.pending_booking_expiry_hours)
    # A request can't be accepted once its tour has started, however long it may wait.
    return min(expires, booking.starts_at)


class BookingOut(_BookingBase):
    """A booking as its traveler sees it."""

    provider: TravelerProviderRef
    contact_email: str
    contact_phone: str | None
    review: ReviewOut | None
    cancellation_deadline: datetime | None = Field(
        default=None,
        description="The last moment the traveler can cancel once the booking is accepted. "
        "While it is pending it can be cancelled at any time. Null when it is over.",
    )
    answer_due_at: datetime | None = Field(
        default=None,
        description="The provider can accept a pending request until this moment at the latest. "
        "Null once it is answered.",
    )
    completion_hold_note: str | None = Field(
        description="What the traveler wrote when they reported a problem, while it is held."
    )

    @classmethod
    def build(cls, booking: Booking, settings: PlatformSettings) -> Self:
        out = cls.model_validate(booking)._with_auto_complete(booking, settings)
        if booking.status in (BookingStatus.pending, BookingStatus.accepted):
            out.cancellation_deadline = cancellation_deadline(
                booking.starts_at, settings.cancellation_cutoff_hours
            )
        out.answer_due_at = _answer_due_at(booking, settings)
        allowed = settings.show_provider_contact_to_travelers
        if not allowed or booking.status not in CONTACT_STATUSES:
            out.provider.contact_email = out.provider.phone = None
        return out


class ProviderBookingOut(_BookingBase):
    """A booking as the tour's provider sees it.

    Email and phone are null until the booking is accepted."""

    contact_email: str | None
    contact_phone: str | None
    answer_due_at: datetime | None = Field(
        default=None,
        description="You can accept a pending request until this moment at the latest. "
        "Null once it is answered.",
    )

    @classmethod
    def build(cls, booking: Booking, settings: PlatformSettings) -> Self:
        out = cls.model_validate(booking)._with_auto_complete(booking, settings)
        out.answer_due_at = _answer_due_at(booking, settings)
        if booking.status not in CONTACT_STATUSES:
            out.contact_email = out.contact_phone = None
        return out


class BookingAccept(RequestModel):
    note: Note | None = None


class BookingReject(RequestModel):
    note: Note


class BookingCancel(RequestModel):
    reason: Note | None = None


ProblemNote = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
]


class BookingProblemReport(RequestModel):
    """What went wrong. Our team reads it; the provider doesn't."""

    note: ProblemNote


class BookingTravelerRef(ResponseModel):
    id: uuid.UUID
    name: str
    email: str


class AdminBookingOut(_BookingBase):
    provider: BookingProviderRef
    contact_email: str
    contact_phone: str | None
    traveler: BookingTravelerRef
    completion_hold_note: str | None = Field(
        description="What the traveler wrote when they reported a problem, while it is held."
    )

    @classmethod
    def build(cls, booking: Booking, settings: PlatformSettings) -> Self:
        return cls.model_validate(booking)._with_auto_complete(booking, settings)


class AdminBookingCancel(RequestModel):
    """Cancel a pending or accepted booking. The cancellation deadline does not apply to admins."""

    status: Literal["cancelled"]
    reason: Note


class AdminBookingComplete(RequestModel):
    """Complete an accepted booking once its tour has started, or correct a no-show."""

    status: Literal["completed"]


class AdminBookingNoShow(RequestModel):
    """Mark an accepted booking as a no-show once its tour has started, or correct a completed
    one that has no review (409 REVIEW_EXISTS_FOR_BOOKING)."""

    status: Literal["no_show"]


class AdminHoldRelease(RequestModel):
    """End a traveler's problem report without changing the status: the booking completes by
    itself again."""

    hold: Literal[False]


def _admin_change(value: Any) -> str | None:
    """Which change an admin sends: a new status, or {"hold": false}."""
    if isinstance(value, dict):
        status = value.get("status")
        return str(status) if status is not None else ("hold" if "hold" in value else None)
    return str(getattr(value, "status", "hold"))


AdminBookingUpdate = Annotated[
    Annotated[AdminBookingCancel, Tag("cancelled")]
    | Annotated[AdminBookingComplete, Tag("completed")]
    | Annotated[AdminBookingNoShow, Tag("no_show")]
    | Annotated[AdminHoldRelease, Tag("hold")],
    Discriminator(_admin_change),
]
