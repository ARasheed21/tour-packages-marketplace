"""What an audit entry is (A§6). Stdlib and pydantic only, so another project can copy it."""

from collections.abc import Collection, Mapping
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

ActorType = Literal["user", "system", "service"]
JsonScalar = str | int | float | bool | None

REDACTED = "[hidden]"

# The decisions for which an admin types a reason. No other action may carry typed text.
ADMIN_NOTE_ACTIONS = frozenset(
    {
        "user.suspended",
        "user.reactivated",
        "provider.rejected",
        "provider.suspended",
        "tour.rejected",
        "tour.hidden",
        "review.hidden",
    }
)

Action = Annotated[
    str, StringConstraints(pattern=r"^[a-z_]+\.[a-z_]+$", min_length=3, max_length=80)
]
ReasonCode = Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")]
# As long as the longest reason the API lets an admin type.
Note = Annotated[str, StringConstraints(max_length=1000)]
Change = Annotated[list[JsonScalar], Field(min_length=2, max_length=2)]  # [old, new]


class AuditEntry(BaseModel):
    """Who did what to which thing. The writer adds the context: address, request and source."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Action  # "<entity>.<past-tense verb>"
    entity_type: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    entity_id: UUID | None  # none only for singletons, such as the settings
    actor_id: UUID | None  # none for the system
    actor_type: ActorType = "user"  # "system" when there is no actor
    changes: dict[str, Change] | None = None
    reason: ReasonCode | None = None  # a code, never typed text
    note: Note | None = None  # an admin's typed reason, see ADMIN_NOTE_ACTIONS
    metadata: dict[str, JsonScalar | list[JsonScalar]] | None = None  # small, flat facts

    @model_validator(mode="before")
    @classmethod
    def _nobody_is_the_system(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("actor_id") is None and "actor_type" not in data:
            return data | {"actor_type": "system"}
        return data

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.actor_id is None) != (self.actor_type == "system"):
            raise ValueError("the system, and only the system, acts without an actor_id")
        if self.note is not None and self.action not in ADMIN_NOTE_ACTIONS:
            raise ValueError(f"{self.action} may not carry a note")
        return self


def _json(value: Any) -> JsonScalar:
    if isinstance(value, Enum):
        return _json(value.value)
    if value is None or isinstance(value, str | int | float):  # a bool is an int
        return value
    if isinstance(value, date):  # also a datetime
        return value.isoformat()
    if isinstance(value, Decimal | UUID):
        return str(value)
    raise TypeError(f"{type(value).__name__} does not fit into an audit entry")


def diff(
    before: Mapping[str, Any], after: Mapping[str, Any], *, redact: Collection[str] = ()
) -> dict[str, list[JsonScalar]]:
    """The fields of ``after`` whose value changed, as [old, new]. ``after`` may be partial.

    A redacted field shows that it changed, not what it was."""
    return {
        field: [REDACTED, REDACTED] if field in redact else [_json(before.get(field)), _json(new)]
        for field, new in after.items()
        if before.get(field) != new
    }
