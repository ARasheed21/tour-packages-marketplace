"""What a cancellation policy says, and what follows from it at a moment.

A booking keeps these terms as they were when it was made, so a later change of the policy never
touches it. Hours are elapsed hours before the tour's exact start (`starts_at`, UTC)."""

from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_HOURS = 2160  # 90 days
MAX_RULES = 5
CENTS = Decimal("0.01")


class Rule(BaseModel):
    """From `min_hours_before` the start, cancelling costs `penalty_percent` of the total."""

    model_config = ConfigDict(frozen=True)

    min_hours_before: Annotated[int, Field(ge=0, le=MAX_HOURS)]
    penalty_percent: Annotated[int, Field(ge=0, le=100)]


class CancellationTerms(BaseModel):
    model_config = ConfigDict(frozen=True)

    policy_id: UUID | None
    name: str
    description: str
    rules: Annotated[tuple[Rule, ...], Field(min_length=1, max_length=MAX_RULES)]

    @field_validator("rules")
    @classmethod
    def _most_hours_first(cls, rules: tuple[Rule, ...]) -> tuple[Rule, ...]:
        return tuple(sorted(rules, key=lambda rule: rule.min_hours_before, reverse=True))

    @model_validator(mode="after")
    def _makes_sense(self) -> Self:
        hours = [rule.min_hours_before for rule in self.rules]
        percents = [rule.penalty_percent for rule in self.rules]
        if len(set(hours)) != len(hours):
            raise ValueError("two rules start at the same number of hours")
        if hours[-1] != 0:
            raise ValueError("a policy needs a rule at 0 hours")
        if percents != sorted(percents):
            raise ValueError("the penalty can't get smaller as the start gets closer")
        return self


# For an open booking without its own copy: the version before this module can still make one
# in the minutes of a deploy. The same as the policy that every tour started with.
FALLBACK_TERMS = CancellationTerms(
    policy_id=None,
    name="Flexible",
    description="Free cancellation until 24 hours before the start. After that, the full price.",
    rules=(
        Rule(min_hours_before=24, penalty_percent=0),
        Rule(min_hours_before=0, penalty_percent=100),
    ),
)


def percent_at(terms: CancellationTerms, starts_at: datetime, now: datetime) -> int:
    """The penalty for cancelling now. Exactly on a limit still counts as before it."""
    for rule in terms.rules:
        if now <= starts_at - timedelta(hours=rule.min_hours_before):
            return rule.penalty_percent
    return terms.rules[-1].penalty_percent


def penalty_amount(total: Decimal, percent: int) -> Decimal:
    return (total * percent / 100).quantize(CENTS, ROUND_HALF_UP)


def _last_moment(terms: CancellationTerms, starts_at: datetime, percent: int) -> datetime | None:
    hours = [r.min_hours_before for r in terms.rules if r.penalty_percent == percent]
    return starts_at - timedelta(hours=min(hours)) if hours else None


def applies_until(terms: CancellationTerms, starts_at: datetime, now: datetime) -> datetime | None:
    """The last moment of the present penalty, or None when it stays until the start."""
    until = _last_moment(terms, starts_at, percent_at(terms, starts_at, now))
    return None if until == starts_at else until


def free_until(terms: CancellationTerms, starts_at: datetime) -> datetime | None:
    """The last moment cancelling costs nothing, or None when it never does."""
    return _last_moment(terms, starts_at, 0)
