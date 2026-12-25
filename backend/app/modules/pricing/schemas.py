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
