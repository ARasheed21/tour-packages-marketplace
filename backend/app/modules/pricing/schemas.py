import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.core.schemas import RequestModel, ResponseModel
from app.modules.pricing.models import DismissReason
from app.modules.tours.schemas import Price


class PriceReasonOut(ResponseModel):
    code: str
    message: str


class PriceSuggestionOut(ResponseModel):
    id: uuid.UUID
    current_price: Decimal
    suggested_price: Decimal
    currency: str
    reasons: list[PriceReasonOut]
    evidence: Literal["good", "limited"] = Field(
        description="`good` when both the sales of the date and similar tours point the same way."
    )
    expires_at: datetime


class NoPriceSuggestionOut(ResponseModel):
    reason: str
    message: str


class DatePriceOut(ResponseModel):
    """A suggestion for one date, or why there is none."""

    tour_date_id: uuid.UUID
    suggestion: PriceSuggestionOut | None
    none: NoPriceSuggestionOut | None


class TourPriceSuggestionsOut(ResponseModel):
    enabled: bool = Field(description="False while our team has switched suggestions off.")
    lowest_price: Decimal | None = Field(
        description="Suggestions never go below it. Only the provider sees it."
    )
    items: list[DatePriceOut] = Field(
        description="The open dates that haven't started, the soonest 100. Empty while the tour "
        "isn't live."
    )


class PriceSuggestionDismiss(RequestModel):
    reason: DismissReason | None = None


class LowestPriceChoice(RequestModel):
    lowest_price: Price | None = Field(description="Null removes it.")


class PriceSuggestionCounts(ResponseModel):
    open: int
    used: int
    dismissed: int
    expired: int = Field(
        description="Nobody answered in time, or a newer suggestion took its place."
    )


class PriceReasonCounts(PriceSuggestionCounts):
    code: str


class PriceDismissReasonCount(ResponseModel):
    reason: DismissReason | None = Field(description="Null: the provider gave none.")
    suggestions: int


class PriceResultOut(ResponseModel):
    """What happened after one kind of answer. That isn't what the answer caused."""

    answer: Literal["used", "dismissed"]
    direction: Literal["raise", "cut"]
    suggestions: int = Field(
        description="Those whose 14 days after the answer are over, or whose date has started. "
        "Both averages are about them."
    )
    bookings_per_day_before: float | None = Field(
        description="Accepted bookings per date and day, in the 14 days before the answer or "
        "since the date was made. Null under `min_results` suggestions."
    )
    bookings_per_day_after: float | None = Field(
        description="The same for the 14 days after it, or until the date starts."
    )
    past_dates: int = Field(description="Their dates that have started, each counted once.")
    share_sold: float | None = Field(
        description="Places sold on the past dates, from 0 to 1. Null under `min_results` dates."
    )


class PricingReportOut(ResponseModel):
    days: int
    min_results: int = Field(description="How many it takes before an average is shown.")
    counts: PriceSuggestionCounts
    dismiss_reasons: list[PriceDismissReasonCount]
    reasons: list[PriceReasonCounts] = Field(
        description="A suggestion with two reasons counts under both."
    )
    results: list[PriceResultOut]
