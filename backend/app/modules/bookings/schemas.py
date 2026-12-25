import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import Discriminator, EmailStr, Field, StringConstraints, Tag

from app.contracts.payments import (
    Money,
    PaymentMode,
    PaymentState,
    PaymentView,
    RefundReason,
    RefundStatus,
    RefundView,
)
from app.core.clock import utc_now
from app.core.schemas import (
    DialablePhone,
    LocalTime,
    Name,
    Phone,
    RequestModel,
    ResponseModel,
    dialable,
)
from app.modules.bookings.models import (
    Booking,
    BookingStatus,
    CancelledBy,
    CompletedBy,
    ExpiredReason,
)
from app.modules.bookings.penalty import cancellation_now
from app.modules.bookings.states import auto_complete_at
from app.modules.cancellation.schemas import CancellationNow, CancellationTermsOut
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
    cancellation_policy_id: uuid.UUID | None = Field(
        default=None,
        description="The `policy_id` of the tour's `cancellation_terms` that the traveler saw. "
        "If the tour has another policy by now, nothing is booked and the answer is 409 "
        "CANCELLATION_POLICY_CHANGED. Not checked when left out.",
    )
    price_per_person: Decimal | None = Field(
        default=None,
        ge=0,
        max_digits=10,
        decimal_places=2,
        description="The price that the traveler saw. If the date has another price by now, "
        "nothing is booked and the answer is 409 PRICE_CHANGED. Not checked when left out.",
    )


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
    cancelled_by: CancelledBy | None = Field(
        default=None, description="Null when nobody cancelled, or when it isn't known any more."
    )
    cancellation_terms: CancellationTermsOut | None = Field(
        default=None,
        description="The tour's cancellation policy when the booking was made. Null for bookings "
        "that were over before there were policies.",
    )
    free_cancellation: bool = Field(
        default=False,
        description="Our team moved the start after the booking was made, so the traveler can "
        "cancel for free until the new start.",
    )
    penalty_percent: int | None = Field(
        default=None,
        description="What the cancellation or the no-show costs under the policy. It is only "
        "collected for a booking that was paid online. Null when nothing is due or it isn't "
        "known, 0 for a free cancellation.",
    )
    penalty_amount: Decimal | None = None
    expired_reason: ExpiredReason | None = Field(
        description="Why the platform closed the request, when the status is expired: "
        "no_answer (the provider did not answer in time), date_passed (the tour started first) "
        "or payment_timeout (accepted, but not paid in time)."
    )
    payment_required: bool = Field(
        default=False,
        description="The traveler pays this booking online once the provider has accepted. "
        "Decided when it was made.",
    )
    payment_due_at: datetime | None = Field(
        default=None,
        description="Until when it has to be paid, once the provider has accepted. Never later "
        "than the start.",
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
    cancellation_now: CancellationNow | None = Field(
        default=None,
        description="What cancelling costs at this moment. Null when it can't be cancelled.",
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
        out.cancellation_now = cancellation_now(booking, utc_now())
        out.answer_due_at = _answer_due_at(booking, settings)
        allowed = settings.show_provider_contact_to_travelers
        if not allowed or booking.status not in CONTACT_STATUSES:
            out.provider.contact_email = out.provider.phone = None
        return out


class ProviderBookingOut(_BookingBase):
    """A booking as the tour's provider sees it.

    Email and phone are null until the booking is accepted, and paid if it is paid online."""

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


class BookingPaymentStart(RequestModel):
    phone: DialablePhone | None = Field(
        default=None,
        description="The payment company needs one (422 PHONE_REQUIRED). It is saved on a "
        "booking that has none.",
    )
    fresh: bool = Field(
        default=False,
        description="The last link didn't work: check it, and make a new one if it isn't paid.",
    )


class BookingPaymentLink(ResponseModel):
    url: str = Field(description="The payment company's page. Send the traveler there.")


class BookingRefundOut(ResponseModel):
    """Money that goes back to the traveler's card or wallet."""

    amount: Decimal
    reason: RefundReason = Field(
        description="cancelled, paid_late (it came after the booking had closed), paid_twice, or "
        "admin (our team gives back more than the policy says)."
    )
    state: Literal["on_its_way", "returned", "returned_otherwise"] = Field(
        description="returned: the payment company sent it, and the bank decides when it shows. "
        "returned_otherwise: our team returned it in another way."
    )
    asked_at: datetime
    returned_at: datetime | None

    @classmethod
    def build(cls, refund: RefundView) -> Self:
        state: Literal["on_its_way", "returned", "returned_otherwise"] = "on_its_way"
        if refund.status is RefundStatus.done:
            state = "returned"
        elif refund.status is RefundStatus.closed:
            state = "returned_otherwise"
        return cls(
            amount=refund.amount.amount_minor * Decimal("0.01"),
            reason=refund.reason,
            state=state,
            asked_at=refund.asked_at,
            returned_at=refund.done_at,
        )


class RefundIfCancelled(ResponseModel):
    penalty_amount: Decimal = Field(description="The same as in `cancellation_now`.")
    amount: Decimal = Field(description="In the payment's `currency`.")


class BookingPaymentOut(ResponseModel):
    """What a booking costs and whether it is paid. Until the first try to pay, the charged
    amount is today's; from then on it is fixed."""

    booking_id: uuid.UUID
    booking_status: BookingStatus
    state: PaymentState
    mode: PaymentMode = Field(description="In `test`, no real money moves.")
    price: Decimal
    price_currency: str
    amount: Decimal | None = Field(
        description="What is charged. Null while there is no exchange rate: paying is paused."
    )
    currency: str | None
    rate: Decimal | None = Field(description="How much of `currency` one `price_currency` is.")
    rate_day: dt.date | None
    due_at: datetime | None
    can_pay: bool
    phone_needed: bool
    waiting: bool = Field(
        description="A payment page is open, so its result may still come. Ask with "
        "`POST …/payment/check`."
    )
    declined: bool = Field(description="The last try failed. Another one can be made.")
    paid_at: datetime | None
    refunds: list[BookingRefundOut] = Field(
        default_factory=list, description="Oldest first, in `currency`."
    )
    refund_if_cancelled: RefundIfCancelled | None = Field(
        default=None,
        description="What goes back when the traveler cancels now. Null when they can't, or when "
        "nothing is paid.",
    )

    @classmethod
    def build(
        cls, booking: Booking, view: PaymentView, if_cancelled: tuple[Decimal, Money] | None
    ) -> Self:
        cents = Decimal("0.01")
        waits = booking.status is BookingStatus.awaiting_payment
        due_at = booking.payment_due_at
        return cls(
            booking_id=booking.id,
            booking_status=booking.status,
            state=view.state,
            mode=view.mode,
            price=view.price.amount_minor * cents,
            price_currency=view.price.currency,
            amount=view.amount.amount_minor * cents if view.amount else None,
            currency=view.amount.currency if view.amount else None,
            rate=Decimal(view.rate) if view.rate else None,
            rate_day=dt.date.fromisoformat(view.rate_day) if view.rate_day else None,
            due_at=due_at,
            can_pay=waits
            and view.state is PaymentState.unpaid
            and view.amount is not None
            and due_at is not None
            and utc_now() < due_at,
            phone_needed=waits and dialable(booking.contact_phone) is None,
            waiting=view.waiting,
            declined=view.declined,
            paid_at=view.paid_at,
            refunds=[BookingRefundOut.build(refund) for refund in view.refunds],
            refund_if_cancelled=RefundIfCancelled(
                penalty_amount=if_cancelled[0], amount=if_cancelled[1].amount_minor * cents
            )
            if if_cancelled
            else None,
        )


class BookingAccept(RequestModel):
    note: Note | None = None


class BookingReject(RequestModel):
    note: Note


class ProviderBookingCancel(RequestModel):
    """The traveler reads the reason."""

    reason: Note


class BookingCancel(RequestModel):
    reason: Note | None = None
    confirmed_penalty: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)] = Field(
        default=Decimal(0),
        description="The `penalty_amount` the traveler agreed to. If another amount is due by "
        "now, nothing is cancelled and the answer is 409 CANCELLATION_PENALTY_CHANGED.",
    )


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
    """Cancel an open booking. It costs the traveler nothing, at any time."""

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
