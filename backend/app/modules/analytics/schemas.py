from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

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


class EventCount(BaseModel):
    name: str
    source: Literal["web", "server"]
    events: int
    visits: int = Field(description="0 for the server's events, which belong to no visit.")


class DayCount(BaseModel):
    day: date
    web: int
    server: int
    dropped: int


class DropCount(BaseModel):
    source: Literal["web", "server"]
    reason: str = Field(
        description="`unknown` name, `invalid` properties, `subject` unknown or not public, "
        "`late`, `bot`, or `failed` by an error."
    )
    events: int


class CrossCheckOut(BaseModel):
    """The same moment, counted by both. Browsers that block counting make `web` smaller."""

    web_event: str
    server_event: str
    web: int
    server: int


class HealthOut(BaseModel):
    collecting: bool = Field(description="False while the setting `ANALYTICS` is `off`.")
    first_day: date
    last_day: date = Field(description="Today. All days are UTC.")
    events: list[EventCount] = Field(description="Every event there is, also those with 0.")
    days: list[DayCount] = Field(description="Every day of the period, oldest first.")
    drops: list[DropCount]
    cross_checks: list[CrossCheckOut]
    web_events_with_country: int = Field(description="Of the website's events.")
    stored_events: int = Field(description="All raw events there are now.")
    max_stored_events: int = Field(description="Above this the oldest go early.")
    storage_bytes: int = Field(description="All tables of the service, with their indexes.")
    totals_updated_at: datetime | None = Field(
        description="When the scheduled jobs last computed the daily totals."
    )
