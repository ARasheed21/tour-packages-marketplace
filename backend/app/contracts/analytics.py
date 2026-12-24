"""What a project tells the analytics service about itself (N§5, N§6.1, N§8, N§9): its events,
its daily totals, its reports and the facts it knows about a subject. Stdlib and pydantic only.

A *subject* is what the events are about (a tour, a product, a room type) and its *owner* is the
business behind it. The service knows neither word's meaning."""

import re
import types
import typing
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from pydantic.fields import FieldInfo

NAME = re.compile(r"[a-z_]{3,40}")
DIMENSION = re.compile(r"[a-z_]{1,40}")

# Known for every event, so any total may be grouped by them without a property.
COLUMN_DIMENSIONS = ("channel", "country", "device")

Source = Literal["web", "server"]


def _cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


# An amount of money, always with two decimals, so that equal prices are equal as text too. Its
# currency is a property of its own.
Price = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2), AfterValidator(_cents)]


class EventProps(BaseModel):
    """What an event carries. Only numbers, booleans, dates, ids, fixed choices and text with a
    strict pattern: nothing a person typed can get in (`check_props`)."""

    model_config = ConfigDict(extra="forbid", frozen=True)


_PLAIN = (int, float, Decimal, bool, date, datetime, UUID)
# A pattern that lets one of these through would let typed text through.
_TYPED_TEXT = ("Mona Adel", "mona@example.com", "+20 100 000 0000", "Two rooms, please.")


def _strict_pattern(metadata: list[Any]) -> bool:
    patterns = [p for m in metadata if (p := getattr(m, "pattern", None)) is not None]
    return any(
        pattern.startswith("^")
        and pattern.endswith("$")
        and not any(re.search(pattern, text) for text in _TYPED_TEXT)
        for pattern in patterns
    )


def _allowed(annotation: Any, metadata: list[Any]) -> bool:
    origin = typing.get_origin(annotation)
    if origin is Annotated:
        inner, *more = typing.get_args(annotation)
        return _allowed(inner, [*metadata, *more])
    if origin in (typing.Union, types.UnionType):
        return all(
            arg is type(None) or _allowed(arg, metadata) for arg in typing.get_args(annotation)
        )
    if origin is Literal:
        return True
    if not isinstance(annotation, type):
        return False
    if issubclass(annotation, Enum) or annotation in _PLAIN:
        return True
    # Field metadata may be wrapped in a FieldInfo, as in Annotated[str, Field(pattern=...)].
    flat = [n for m in metadata for n in (m.metadata if isinstance(m, FieldInfo) else [m])]
    return annotation is str and _strict_pattern(flat)


def check_props(model: type[EventProps]) -> None:
    """Refuse a model that could carry what a person typed."""
    for name, info in model.model_fields.items():
        if not DIMENSION.fullmatch(name):
            raise ValueError(f"{model.__name__}.{name} is not a valid name")
        if not _allowed(info.annotation, list(info.metadata)):
            raise ValueError(
                f"{model.__name__}.{name}: only numbers, booleans, dates, ids, fixed choices "
                "and text with a strict pattern"
            )


OTHER = "other"  # instead of a value the host does not know


@dataclass(frozen=True)
class EventSpec:
    """One kind of event. `source`: who reports it, the browser or the server.

    `subject`: it is about a subject, which must exist (and be public, when the browser says so).
    `item`: the property that names one item of the subject, such as a date of a tour.
    `shown`: properties that say what the page showed. When the real value differs (a cached
    page) the event keeps the shown one and gets `<name>_current: false`.
    `known`: text properties whose value must be one the host knows. Others are kept as OTHER, so
    nobody can make up values that each get totals of their own."""

    name: str
    source: Source
    props: type[EventProps] = EventProps
    subject: bool = False
    item: str | None = None
    shown: tuple[str, ...] = ()
    known: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not NAME.fullmatch(self.name):
            raise ValueError(f"{self.name!r} is not a valid event name")
        check_props(self.props)
        named = (*self.shown, *((self.item,) if self.item else ()))
        if missing := [n for n in (*named, *self.known) if n not in self.props.model_fields]:
            raise ValueError(f"{self.name}: no property {', '.join(missing)}")
        if named and not self.subject:
            raise ValueError(f"{self.name}: `item` and `shown` need a subject")


@dataclass(frozen=True)
class Buckets:
    """Groups a number: edges (0, 2, 4) give "0-1", "2-3" and "4+". Below the first: none."""

    prop: str
    edges: tuple[int, ...]

    def __post_init__(self) -> None:
        if not self.edges or list(self.edges) != sorted(set(self.edges)):
            raise ValueError(f"{self.prop}: the edges must rise")

    def labels(self) -> list[tuple[int, int | None, str]]:
        """(from, up to but not including, label), lowest first."""
        found: list[tuple[int, int | None, str]] = []
        for low, high in zip(self.edges, (*self.edges[1:], None), strict=True):
            if high is None:
                found.append((low, None, f"{low}+"))
            else:
                found.append((low, high, str(low) if high == low + 1 else f"{low}-{high - 1}"))
        return found


@dataclass(frozen=True)
class RollupSpec:
    """One kind of daily total: how many events and visits, per event and group.

    `by`: nothing, the owner, or the subject (with its owner). `dims`: properties, facts,
    buckets or `COLUMN_DIMENSIONS`. `separate`: one set of rows per dimension, not one per
    combination. `value`: a property to add up; amounts of different currencies never mix, so
    `currency` must be a dimension then. `current`: leave out events that showed an old value of
    these. `detailed` totals are deleted after some months, the others are kept."""

    name: str
    events: tuple[str, ...]
    by: Literal["owner", "subject"] | None = None
    dims: tuple[str, ...] = ()
    separate: bool = False
    value: str | None = None
    current: tuple[str, ...] = ()
    detailed: bool = True

    def __post_init__(self) -> None:
        if not NAME.fullmatch(self.name):
            raise ValueError(f"{self.name!r} is not a valid total name")
        for dim in (*self.dims, *self.current):
            if not DIMENSION.fullmatch(dim):
                raise ValueError(f"{self.name}: {dim!r} is not a valid dimension name")
        if not self.events:
            raise ValueError(f"{self.name}: no events")
        if self.separate and not self.dims:
            raise ValueError(f"{self.name}: `separate` needs dimensions")
        if self.value and (self.separate or "currency" not in self.dims):
            raise ValueError(f"{self.name}: a value needs `currency` among its dimensions")


@dataclass(frozen=True)
class CrossCheck:
    """The same moment, reported by both: the browser's `web` event and the `server`'s own. The
    server misses none, so the difference is what browsers didn't report."""

    web: str
    server: str


@dataclass(frozen=True)
class Figure:
    """One number of a report: how often `event` happened, or in how many visits."""

    name: str
    event: str
    count: Literal["events", "visits"] = "events"


@dataclass(frozen=True)
class FunnelStep:
    """`optional`: not everybody passes here, so fewer than in the next step is normal."""

    event: str
    optional: bool = False


@dataclass(frozen=True)
class DemandSpec:
    """What people look for. `total` counts the searches, `by` are the dimensions to list, and
    `empty` is the dimension and value of a search that found nothing."""

    total: str
    by: tuple[str, ...]
    empty: tuple[str, str]


@dataclass(frozen=True)
class ReportSpec:
    """What the reports are made of. `site`, `owner` and `subject` name the totals of those
    three levels, `value` the one that adds up the money of `value_event`. All steps of the
    funnel come from the browser: counts of both sides never go into one rate (N§6.4)."""

    site: str
    owner: str
    subject: str
    site_figures: tuple[Figure, ...]
    owner_figures: tuple[Figure, ...]  # for one owner, and for each subject
    funnel: tuple[FunnelStep, ...]
    value: str
    value_event: str
    traffic: str | None = None  # a `separate` total
    demand: DemandSpec | None = None
    refusals: str | None = None  # a total with the one dimension that says why


@dataclass(frozen=True)
class AnalyticsConfig:
    """Everything the service knows about the project. Mistakes stop the start."""

    events: tuple[EventSpec, ...]
    rollups: tuple[RollupSpec, ...]
    facts: type[EventProps] = EventProps  # what the project knows about a subject
    buckets: Mapping[str, Buckets] = field(default_factory=dict)
    cross_checks: tuple[CrossCheck, ...] = ()  # for the health report
    reports: ReportSpec | None = None  # needed for the report routes
    by_name: Mapping[str, EventSpec] = field(init=False)

    def __post_init__(self) -> None:
        by_name = {spec.name: spec for spec in self.events}
        object.__setattr__(self, "by_name", by_name)
        if len(by_name) != len(self.events):
            raise ValueError("two events have the same name")
        if len({spec.name for spec in self.rollups}) != len(self.rollups):
            raise ValueError("two totals have the same name")
        check_props(self.facts)
        for event in self.events:
            if missing := [n for n in event.shown if n not in self.facts.model_fields]:
                raise ValueError(f"{event.name}: no fact {', '.join(missing)} to compare with")
        for name in self.buckets:
            if not DIMENSION.fullmatch(name):
                raise ValueError(f"{name!r} is not a valid dimension name")
        for rollup in self.rollups:
            self._check(rollup)
        for check in self.cross_checks:
            for name, source in ((check.web, "web"), (check.server, "server")):
                if name not in by_name or by_name[name].source != source:
                    raise ValueError(f"{name!r} is not a {source} event")
        if self.reports:
            self._check_reports(self.reports)

    def _check_reports(self, spec: ReportSpec) -> None:
        totals = {rollup.name: rollup for rollup in self.rollups}

        def need(name: str, events: Collection[str], ok: Callable[[RollupSpec], bool]) -> None:
            total = totals.get(name)
            if total is None or not ok(total):
                raise ValueError(f"reports: {name!r} is not a total of the right kind")
            if missing := [event for event in events if event not in total.events]:
                raise ValueError(f"reports: {name} doesn't count {', '.join(missing)}")

        steps = [step.event for step in spec.funnel]
        if not steps or any(self.by_name[s].source != "web" for s in steps if s in self.by_name):
            raise ValueError("reports: the funnel needs steps, all of them from the browser")
        if any(
            figure.count == "visits" and self.by_name[figure.event].source == "server"
            for figure in (*spec.site_figures, *spec.owner_figures)
            if figure.event in self.by_name
        ):
            raise ValueError("reports: the server's events belong to no visit")
        site = [figure.event for figure in spec.site_figures] + steps
        own = [figure.event for figure in spec.owner_figures] + steps
        need(spec.site, site, lambda t: t.by is None and not t.dims)
        need(spec.owner, own, lambda t: t.by == "owner" and not t.dims)
        need(spec.subject, own, lambda t: t.by == "subject" and not t.dims)
        need(spec.value, [spec.value_event], lambda t: t.by == "subject" and t.value is not None)
        if spec.traffic:
            need(spec.traffic, (), lambda t: t.separate)
        if demand := spec.demand:
            listed = {*demand.by, demand.empty[0]}
            need(demand.total, (), lambda t: not t.separate and listed <= set(t.dims))
        if spec.refusals:
            need(spec.refusals, (), lambda t: len(t.dims) == 1)

    def _check(self, rollup: RollupSpec) -> None:
        if unknown := [name for name in rollup.events if name not in self.by_name]:
            raise ValueError(f"{rollup.name}: unknown events {', '.join(unknown)}")
        specs = [self.by_name[name] for name in rollup.events]
        if rollup.by and any(not spec.subject for spec in specs):
            raise ValueError(f"{rollup.name}: every event needs a subject to group by it")
        known = {name for spec in specs for name in spec.props.model_fields}
        if any(spec.subject for spec in specs):
            known |= set(self.facts.model_fields)
        used = [self.buckets[d].prop if d in self.buckets else d for d in rollup.dims]
        used += [rollup.value] if rollup.value else []
        if missing := [n for n in used if n not in known and n not in COLUMN_DIMENSIONS]:
            raise ValueError(f"{rollup.name}: no event has {', '.join(missing)}")


@dataclass(frozen=True)
class SubjectRef:
    subject_id: UUID
    item_id: UUID | None = None


@dataclass(frozen=True)
class Subject:
    """What the project says about a subject now. `facts` is the config's `facts` model."""

    id: UUID
    owner_id: UUID
    facts: EventProps


@dataclass(frozen=True)
class ServerEvent:
    """A business event, from the project's own code. Its properties win over the facts: they
    say how things were when it happened."""

    name: str
    occurred_at: datetime
    subject_id: UUID | None
    props: EventProps


@dataclass(frozen=True)
class HistoryItem:
    """One thing on offer now, such as a date of a tour at a price."""

    item_id: UUID
    subject_id: UUID
    owner_id: UUID
    values: EventProps


@dataclass(frozen=True)
class VisitContext:
    """Where a browser's call came from. Used to count visits, never stored."""

    address: str
    user_agent: str
    country: str | None = None  # two letters, from a source the visitor can't write
