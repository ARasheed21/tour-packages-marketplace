import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import Field

from app.core.schemas import ResponseModel


class CancellationRuleOut(ResponseModel):
    min_hours_before: int = Field(
        description="The rule applies from this many hours before the start, until the next rule."
    )
    penalty_percent: int = Field(description="The share of the booking's total price.")


class CancellationTermsOut(ResponseModel):
    """A cancellation policy. The rules have the most hours first; the last one is at 0 hours."""

    policy_id: uuid.UUID | None
    name: str
    description: str
    rules: list[CancellationRuleOut]


class CancellationNow(ResponseModel):
    """What it costs the traveler to cancel at this moment."""

    penalty_percent: int
    penalty_amount: Decimal
    applies_until: datetime | None = Field(
        description="The last moment of this penalty. Null when it stays until the start, or "
        "until a pending request is answered."
    )
