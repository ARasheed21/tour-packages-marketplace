"""What the numbers say (N§9), from the daily totals. Every report is for one owner or for
everybody, and that comes from the host's sign-in, never from the request.

Shares only compare browser events with browser events: visitors can block those, so dividing
the server's bookings by them would say too much (N§6.4)."""

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Row, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.analytics import Figure, ReportSpec, SubjectRef
from app.core.errors import NotFoundError
from app.modules.analytics.context import AnalyticsContext
from app.modules.analytics.models import AnalyticsDay, AnalyticsRollup
from app.modules.analytics.rollup import LOCK, roll_up_day
from app.modules.analytics.schemas import (
    DemandGroup,
    DemandList,
    DemandOut,
    FigureOut,
    FunnelOut,
    Money,
    MoneyFigure,
    OverviewOut,
    PeriodOut,
    ReasonCount,
    SeriesPoint,
    StepOut,
    SubjectRow,
    SubjectsOut,
    TrafficGroup,
    TrafficList,
    TrafficOut,
)
from app.modules.analytics.visits import MAX_AGE, closes_at

By = Literal["day", "week", "month"]
MIN_VISITS_FOR_SHARE = 20  # below this a share says more about chance than about the page
MIN_GROUP_VISITS = 5  # smaller groups of visitors are not named
MAX_ROWS = 100
FRESH_FOR = timedelta(minutes=5)

R = AnalyticsRollup


@dataclass(frozen=True)
class Period:
    """UTC days, the first and the last included."""

    first: date
    last: date

    @property
    def days(self) -> int:
        return (self.last - self.first).days + 1

    @property
    def previous(self) -> "Period":
        """As many days, just before."""
        return Period(self.first - timedelta(days=self.days), self.first - timedelta(days=1))


def group_start(day: date, by: By) -> date:
    if by == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if by == "month" else day


def share(part: int, whole: int) -> float | None:
    """None with too few visits. At most 1: someone can enter in the middle, or a visit can go
    on after midnight, which begins a new one."""
    return min(1.0, round(part / whole, 4)) if whole >= MIN_VISITS_FOR_SHARE else None


class Reports:
    """The reports of one owner, or of everybody when `owner` is None."""

    def __init__(self, session: AsyncSession, ctx: AnalyticsContext, owner: UUID | None) -> None:
        if ctx.config.reports is None:
            raise RuntimeError("AnalyticsConfig.reports is missing")
        self.session = session
        self.ctx = ctx
        self.owner = owner
        self.spec: ReportSpec = ctx.config.reports
        self.now = ctx.clock().astimezone(UTC)

    async def overview(self, period: Period, by: By) -> OverviewOut:
        about = await self._prepare(period)
        spec, before = self.spec, period.previous
        figures = spec.site_figures if self.owner is None else spec.owner_figures
        total = spec.site if self.owner is None else spec.owner
        rows = await self._sums(
            total, {f.event for f in figures}, Period(before.first, period.last), R.day
        )
        now, earlier = _Counts(), _Counts()
        starts = [period.first + timedelta(days=n) for n in range(period.days)]
        series = {group_start(day, by): _Counts() for day in starts}
        for row in rows:
            if row.day < period.first:
                earlier.add(row)
            else:
                now.add(row)
                series[group_start(row.day, by)].add(row)
        # Days before counting began were not empty, they are unknown.
        comparable = about.counting_since is not None and about.counting_since <= before.first
        money, money_before = await self._money(period), await self._money(before)
        return OverviewOut(
            **about.model_dump(),
            by=by,
            figures=[
                FigureOut(
                    name=f.name, value=now.of(f), previous=earlier.of(f) if comparable else None
                )
                for f in figures
            ],
            value=[
                MoneyFigure(
                    currency=currency,
                    amount=money[currency],
                    previous=money_before[currency] if comparable else None,
                )
                for currency in sorted(money.keys() | (money_before.keys() if comparable else ()))
            ],
            series=[
                SeriesPoint(
                    start=max(start, period.first), values={f.name: counts.of(f) for f in figures}
                )
                for start, counts in series.items()
            ],
        )

    async def subjects(self, period: Period) -> SubjectsOut:
        """Every subject with something in the period, the most visited first."""
        about = await self._prepare(period)
        spec = self.spec
        steps = [step.event for step in spec.funnel]
        figures = spec.owner_figures
        found: defaultdict[UUID, _Counts] = defaultdict(_Counts)
        events = {*steps, *(f.event for f in figures)}
        for row in await self._sums(spec.subject, events, period, R.subject_id):
            found[row.subject_id].add(row)
        money: defaultdict[UUID, list[Money]] = defaultdict(list)
        for row in await self._values(period, R.subject_id):
            money[row.subject_id].append(Money(currency=row.currency, amount=row.value))

        def rank(item: tuple[UUID, _Counts]) -> tuple[int, int, str]:
            subject_id, counts = item
            return -counts.visits[steps[0]], -sum(counts.events.values()), str(subject_id)

        top = sorted(found.items(), key=rank)[:MAX_ROWS]
        labels = await self.ctx.subjects.labels(self.session, [subject_id for subject_id, _ in top])
        return SubjectsOut(
            **about.model_dump(),
            total=len(found),
            items=[
                SubjectRow(
                    subject_id=subject_id,
                    label=labels.get(subject_id),
                    steps=self._steps(counts),
                    figures={f.name: counts.of(f) for f in figures},
                    value=money[subject_id],
                )
                for subject_id, counts in top
            ],
        )

    async def funnel(self, period: Period, subject_id: UUID | None) -> FunnelOut:
        if subject_id is not None:
            await self._check_own(subject_id)
        about = await self._prepare(period)
        spec = self.spec
        total = spec.site if self.owner is None else spec.owner
        counts = _Counts()
        for row in await self._sums(
            spec.subject if subject_id else total,
            {step.event for step in spec.funnel},
            period,
            subject_id=subject_id,
        ):
            counts.add(row)
        return FunnelOut(**about.model_dump(), subject_id=subject_id, steps=self._steps(counts))

    async def traffic(self, period: Period) -> TrafficOut:
        about = await self._prepare(period)
        if self.spec.traffic is None:
            return TrafficOut(**about.model_dump(), dimensions=[])
        total = next(t for t in self.ctx.config.rollups if t.name == self.spec.traffic)
        by_dim: dict[str, defaultdict[str | None, _Counts]] = {
            dim: defaultdict(_Counts) for dim in total.dims
        }
        for row in await self._sums(total.name, total.events, period, R.dims):
            [(dim, value)] = row.dims.items()
            by_dim[dim][value].add(row)
        return TrafficOut(
            **about.model_dump(),
            dimensions=[
                self._traffic_list(dim, total.events, groups) for dim, groups in by_dim.items()
            ],
        )

    async def demand(self, period: Period) -> DemandOut:
        """Counts searches, not visits: one visit can look for several things, and would then
        be in several groups."""
        about = await self._prepare(period)
        searches = empty = 0
        lists: list[DemandList] = []
        if spec := self.spec.demand:
            empty_dim, empty_value = spec.empty
            found: dict[str, Counter[str | None]] = {dim: Counter() for dim in spec.by}
            nothing: dict[str, Counter[str | None]] = {dim: Counter() for dim in spec.by}
            [total] = [t for t in self.ctx.config.rollups if t.name == spec.total]
            for row in await self._sums(spec.total, total.events, period, R.dims):
                is_empty = row.dims.get(empty_dim) == empty_value
                searches += row.events
                empty += row.events if is_empty else 0
                for dim in spec.by:
                    value = row.dims.get(dim)
                    found[dim][value] += row.events
                    nothing[dim][value] += row.events if is_empty else 0
            lists = [
                DemandList(
                    dimension=dim,
                    total=len(found[dim]),
                    groups=[
                        DemandGroup(value=value, searches=count, empty=nothing[dim][value])
                        for value, count in _most_first(found[dim])[:MAX_ROWS]
                    ],
                )
                for dim in spec.by
            ]
        reasons: Counter[str | None] = Counter()
        if self.spec.refusals:
            [refusals] = [t for t in self.ctx.config.rollups if t.name == self.spec.refusals]
            for row in await self._sums(refusals.name, refusals.events, period, R.dims):
                reasons[row.dims.get(refusals.dims[0])] += row.events
        return DemandOut(
            **about.model_dump(),
            searches=searches,
            empty=empty,
            lists=lists,
            refusals=[
                ReasonCount(reason=reason or "other", events=count)
                for reason, count in _most_first(reasons)
            ],
        )

    # --- parts -------------------------------------------------------------------------

    async def _prepare(self, period: Period) -> PeriodOut:
        await self._refresh(period)
        first_day, updated_at = (
            await self.session.execute(
                select(func.min(AnalyticsDay.day), func.max(AnalyticsDay.rolled_at))
            )
        ).one()
        return PeriodOut(
            first_day=period.first,
            last_day=period.last,
            counting_since=first_day,
            updated_at=updated_at,
        )

    async def _refresh(self, period: Period) -> None:
        """Compute the days again that can still change and were last computed over 5 minutes
        ago. Only days too young to close: older ones must close in order, which is the
        scheduled job's work. Whoever finds a day being computed takes what is there."""
        day = self.now.date()
        recent = []
        while closes_at(day) > self.now:
            if period.first <= day <= period.last:
                recent.append(day)
            day -= timedelta(days=1)
        if not recent:
            return
        stmt = select(AnalyticsDay.day, AnalyticsDay.rolled_at).where(AnalyticsDay.day.in_(recent))
        rolled = {row.day: row.rolled_at for row in await self.session.execute(stmt)}
        for day in recent:
            if not _is_stale(day, rolled.get(day), self.now):
                continue
            lock = select(func.pg_try_advisory_xact_lock(LOCK, day.toordinal()))
            if (await self.session.execute(lock)).scalar_one():
                await roll_up_day(self.session, self.ctx.config, day, self.now)
            await self.session.commit()

    async def _check_own(self, subject_id: UUID) -> None:
        ref = SubjectRef(subject_id)
        found = await self.ctx.subjects.resolve(self.session, [ref], public_only=False)
        if ref not in found or (self.owner is not None and found[ref].owner_id != self.owner):
            raise NotFoundError()

    def _conditions(self, total: str, events: Collection[str], period: Period) -> list[Any]:
        conditions = [
            R.rollup == total,
            R.event.in_(events),
            R.day.between(period.first, period.last),
        ]
        if self.owner is not None:
            conditions.append(R.owner_id == self.owner)
        return conditions

    async def _sums(
        self,
        total: str,
        events: Collection[str],
        period: Period,
        *groups: Any,
        subject_id: UUID | None = None,
    ) -> Sequence[Any]:
        """Events and visits by event and `groups`. Visits add up over days: each is of one."""
        stmt = (
            select(
                R.event, *groups, func.sum(R.events).label("events"), func.sum(R.visits).label("n")
            )
            .where(*self._conditions(total, events, period))
            .group_by(R.event, *groups)
        )
        if subject_id is not None:
            stmt = stmt.where(R.subject_id == subject_id)
        rows: Sequence[Any] = (await self.session.execute(stmt)).all()
        return rows

    async def _values(self, period: Period, *groups: Any) -> Sequence[Any]:
        """Amounts by currency and `groups`. Never one amount over currencies."""
        currency = R.dims["currency"].astext.label("currency")
        stmt = (
            select(currency, *groups, func.sum(R.value).label("value"))
            .where(*self._conditions(self.spec.value, [self.spec.value_event], period))
            .group_by(currency, *groups)
            .order_by(currency)
        )
        rows: Sequence[Any] = (await self.session.execute(stmt)).all()
        return rows

    async def _money(self, period: Period) -> defaultdict[str, Decimal]:
        found: defaultdict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for row in await self._values(period):
            found[row.currency] += row.value
        return found

    def _steps(self, counts: "_Counts") -> list[StepOut]:
        first = counts.visits[self.spec.funnel[0].event]
        return [
            StepOut(
                event=step.event,
                optional=step.optional,
                visits=counts.visits[step.event],
                share=share(counts.visits[step.event], first),
            )
            for step in self.spec.funnel
        ]

    @staticmethod
    def _traffic_list(
        dim: str, events: tuple[str, ...], groups: Mapping[str | None, "_Counts"]
    ) -> TrafficList:
        """Groups with few visits go together without a name: with one or two visitors a
        country could point at a person."""
        named: list[tuple[str | None, _Counts]] = []
        small = _Counts()
        for value, counts in groups.items():
            if counts.visits[events[0]] >= MIN_GROUP_VISITS:
                named.append((value, counts))
            else:
                small.merge(counts)
        named.sort(key=lambda item: (-item[1].visits[events[0]], item[0] or ""))

        def visits(counts: _Counts) -> dict[str, int]:
            return {event: counts.visits[event] for event in events}

        return TrafficList(
            dimension=dim,
            groups=[
                TrafficGroup(
                    value=value,
                    visits=visits(counts),
                    share=share(counts.visits[events[-1]], counts.visits[events[0]]),
                )
                for value, counts in named
            ],
            small_groups=visits(small) if any(small.visits.values()) else None,
        )


class _Counts:
    """Events and visits by event name."""

    def __init__(self) -> None:
        self.events: Counter[str] = Counter()
        self.visits: Counter[str] = Counter()

    def add(self, row: Row[Any]) -> None:
        self.events[row.event] += row.events
        self.visits[row.event] += row.n

    def merge(self, other: "_Counts") -> None:
        self.events.update(other.events)
        self.visits.update(other.visits)

    def of(self, figure: Figure) -> int:
        return (self.visits if figure.count == "visits" else self.events)[figure.event]


def _most_first(counts: Counter[str | None]) -> list[tuple[str | None, int]]:
    return sorted(counts.items(), key=lambda item: (-item[1], item[0] or ""))


def _is_stale(day: date, rolled_at: datetime | None, now: datetime) -> bool:
    """A finished day is right once it was computed after its last events could arrive."""
    if rolled_at is None:
        return True
    last_arrival = datetime.combine(day + timedelta(days=1), datetime.min.time(), UTC) + MAX_AGE
    return rolled_at < last_arrival and now - rolled_at > FRESH_FOR
