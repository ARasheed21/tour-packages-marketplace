from datetime import date, datetime
from decimal import Decimal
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


# --- the reports -----------------------------------------------------------------------


class PeriodOut(BaseModel):
    first_day: date
    last_day: date = Field(description="Included. All days are UTC.")
    counting_since: date | None = Field(description="The first day with totals of its own.")
    updated_at: datetime | None = Field(description="When totals were last computed.")


class FigureOut(BaseModel):
    name: str
    value: int
    previous: int | None = Field(
        description="In as many days just before. Null when counting began later than that."
    )


class Money(BaseModel):
    currency: str
    amount: Decimal


class MoneyFigure(Money):
    previous: Decimal | None


class SeriesPoint(BaseModel):
    start: date = Field(description="The first day of the day, week (from Monday) or month.")
    values: dict[str, int] = Field(description="By figure name.")


class OverviewOut(PeriodOut):
    by: Literal["day", "week", "month"]
    figures: list[FigureOut]
    value: list[MoneyFigure] = Field(
        description="What the requests add up to, by currency. Not revenue: nothing is paid here."
    )
    series: list[SeriesPoint] = Field(description="The whole period, oldest first.")


class StepOut(BaseModel):
    event: str
    optional: bool = Field(description="Not every visit passes here.")
    visits: int
    share: float | None = Field(
        description="Of the visits in the first step, 0 to 1. Null below 20 visits there."
    )


class SubjectRow(BaseModel):
    subject_id: UUID
    label: str | None = Field(description="Null when it was deleted.")
    steps: list[StepOut]
    figures: dict[str, int] = Field(description="By figure name, as in the overview.")
    value: list[Money]


class SubjectsOut(PeriodOut):
    total: int = Field(description="How many there are. The list has at most 100.")
    items: list[SubjectRow] = Field(description="The most visited first.")


class FunnelOut(PeriodOut):
    subject_id: UUID | None
    steps: list[StepOut] = Field(
        description="Visits that got this far, as their browsers reported it."
    )


class TrafficGroup(BaseModel):
    value: str | None = Field(description="Null when it is not known.")
    visits: dict[str, int] = Field(description="By event name.")
    share: float | None = Field(
        description="The last event's visits of the first's. Null below 20 visits."
    )


class TrafficList(BaseModel):
    dimension: str
    groups: list[TrafficGroup] = Field(description="The most visits first.")
    small_groups: dict[str, int] | None = Field(
        description="Groups with fewer than 5 visits, together and without their names."
    )


class TrafficOut(PeriodOut):
    dimensions: list[TrafficList]


class DemandGroup(BaseModel):
    value: str | None = Field(description="Null when the search named none.")
    searches: int
    empty: int = Field(description="How many of them found nothing.")


class DemandList(BaseModel):
    dimension: str
    total: int = Field(description="How many groups there are. The list has at most 100.")
    groups: list[DemandGroup]


class ReasonCount(BaseModel):
    reason: str
    events: int


class DemandOut(PeriodOut):
    searches: int
    empty: int
    lists: list[DemandList]
    refusals: list[ReasonCount] = Field(description="Requests that were refused, by reason.")
