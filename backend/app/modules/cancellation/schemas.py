import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator

from app.core.schemas import PatchModel, RequestModel, ResponseModel
from app.modules.cancellation.terms import MAX_RULES, Hours, Percent, Rule, ordered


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


# --- the policies themselves -----------------------------------------------------------


class CancellationPolicyOut(ResponseModel):
    id: uuid.UUID
    name: str
    description: str
    is_active: bool = Field(
        description="Whether providers can choose it. Tours that have it keep it."
    )
    is_default: bool = Field(description="New tours start with it. Always exactly one policy.")
    rules: list[CancellationRuleOut]


PolicyName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
PolicyDescription = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class CancellationRuleIn(RequestModel):
    min_hours_before: Hours
    penalty_percent: Percent


class CancellationPolicyCreate(RequestModel):
    """The rules can't be changed afterwards. One is at 0 hours, no two at the same hours, and
    the penalty never gets smaller as the start gets closer."""

    name: PolicyName
    description: PolicyDescription
    rules: Annotated[list[CancellationRuleIn], Field(min_length=1, max_length=MAX_RULES)]

    @field_validator("rules")
    @classmethod
    def _make_sense(cls, rules: list[CancellationRuleIn]) -> list[CancellationRuleIn]:
        ordered([Rule(**rule.model_dump()) for rule in rules])
        return rules


class CancellationPolicyUpdate(PatchModel):
    """The text, and what the policy is used for. Other rules are a new policy."""

    name: PolicyName | None = None
    description: PolicyDescription | None = None
    is_active: bool | None = None
    is_default: Literal[True] | None = Field(
        default=None, description="Takes over from the present default. Only `true`."
    )
