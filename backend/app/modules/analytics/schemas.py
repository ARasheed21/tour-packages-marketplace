from typing import Annotated, Any
from uuid import UUID

from pydantic import Field

from app.core.schemas import RequestModel

MAX_EVENTS = 20


class EventIn(RequestModel):
    id: UUID = Field(description="Random. The same id is stored once, so a call may be repeated.")
    name: Annotated[str, Field(max_length=40)] = Field(examples=["tour_viewed"])
    subject_id: UUID | None = Field(
        default=None, description="What the event is about, such as the tour."
    )
    props: dict[str, Any] = Field(
        default_factory=dict, description="As docs/analytics/catalog.json says for this event."
    )
    age_ms: int = Field(ge=0, le=2**53, description="How long ago it happened, in milliseconds.")


class EventBatch(RequestModel):
    events: list[EventIn] = Field(min_length=1, max_length=MAX_EVENTS)
    referrer: Annotated[str, Field(max_length=255)] | None = Field(
        default=None,
        description="The host of the site the visitor came from. Only its kind is stored.",
    )
