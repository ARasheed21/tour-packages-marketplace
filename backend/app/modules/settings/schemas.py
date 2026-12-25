from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.schemas import PatchModel

ExpiryHours = Annotated[
    int,
    Field(
        strict=True,
        ge=1,
        le=720,
        description="A booking request nobody answers is closed after this many hours.",
    ),
]
OpenRequests = Annotated[
    int,
    Field(
        strict=True,
        ge=1,
        le=100,
        description="How many booking requests a traveler can have waiting for an answer at once.",
    ),
]
AutoCompleteDays = Annotated[
    int,
    Field(
        strict=True,
        ge=1,
        le=30,
        description="An accepted booking completes by itself this many days after its tour "
        "ended, unless the provider marks a no-show or the traveler reports a problem.",
    ),
]
MaxImages = Annotated[int, Field(strict=True, ge=1, le=30)]
CommissionPercent = Annotated[
    int,
    Field(
        strict=True,
        ge=0,
        le=50,
        description="The platform's share of a booking that is paid online, in percent. Each "
        "booking keeps the one it was made with.",
    ),
]
PaymentWindowHours = Annotated[
    int,
    Field(
        strict=True,
        ge=1,
        le=168,
        description="A traveler has this many hours to pay online once the provider has "
        "accepted, and never longer than until the tour starts.",
    ),
]
PayoutWaitDays = Annotated[
    int,
    Field(
        strict=True,
        ge=0,
        le=60,
        description="A provider's share of a booking can be paid out this many days after the "
        "booking closed. With real payments at least 14. A change is for bookings that close "
        "afterwards.",
    ),
]
ShowContact = Annotated[
    bool,
    Field(
        strict=True,
        description="Show travelers the provider's email and phone on their own accepted and "
        "completed bookings.",
    ),
]

PriceSuggestions = Annotated[
    bool,
    Field(
        strict=True,
        description="Suggest prices to providers on the page with their dates. Off: none are made, "
        "and none can be used.",
    ),
]


class PlatformSettings(BaseModel):
    """Every platform setting with its default."""

    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    pending_booking_expiry_hours: ExpiryHours = 48
    max_open_requests_per_traveler: OpenRequests = 10
    auto_complete_after_days: AutoCompleteDays = 3
    max_images_per_tour: MaxImages = 10
    show_provider_contact_to_travelers: ShowContact = False
    commission_percent: CommissionPercent = 10
    payment_window_hours: PaymentWindowHours = 24
    payout_wait_days: PayoutWaitDays = 14
    price_suggestions: PriceSuggestions = True


class PlatformSettingsUpdate(PatchModel):
    """Only the settings you send change. They apply to existing bookings too."""

    pending_booking_expiry_hours: ExpiryHours | None = None
    max_open_requests_per_traveler: OpenRequests | None = None
    auto_complete_after_days: AutoCompleteDays | None = None
    max_images_per_tour: MaxImages | None = None
    show_provider_contact_to_travelers: ShowContact | None = None
    commission_percent: CommissionPercent | None = None
    payment_window_hours: PaymentWindowHours | None = None
    payout_wait_days: PayoutWaitDays | None = None
    price_suggestions: PriceSuggestions | None = None
