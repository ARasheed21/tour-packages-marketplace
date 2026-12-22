"""Whether counting itself works (N§9). The reports about the numbers are in reports.py."""

from collections import Counter
from datetime import UTC, date, timedelta

from sqlalchemy import Text, cast, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.context import AnalyticsContext
from app.modules.analytics.models import (
    AnalyticsCursor,
    AnalyticsDay,
    AnalyticsDrop,
    AnalyticsEvent,
    AnalyticsHistory,
    AnalyticsRollup,
    AnalyticsSalt,
)
from app.modules.analytics.schemas import (
    CrossCheckOut,
    DayCount,
    DropCount,
    EventCount,
    HealthOut,
)

E = AnalyticsEvent
TABLES = (
    AnalyticsEvent,
    AnalyticsRollup,
    AnalyticsHistory,
    AnalyticsDay,
    AnalyticsSalt,
    AnalyticsCursor,
    AnalyticsDrop,
)


async def health(session: AsyncSession, ctx: AnalyticsContext, days: int) -> HealthOut:
    """From the raw events, so that a visit of a minute ago is in it."""
    today = ctx.clock().astimezone(UTC).date()
    first = today - timedelta(days=days - 1)
    events: Counter[str] = Counter()
    visits: Counter[str] = Counter()
    by_day: Counter[tuple[date, str]] = Counter()
    with_country = 0
    counted = (
        select(
            E.day,
            E.name,
            E.source,
            func.count().label("events"),
            func.count(E.visit.distinct()).label("visits"),
            func.count(E.country).label("with_country"),
        )
        .where(E.day >= first)
        .group_by(E.day, E.name, E.source)
    )
    for row in await session.execute(counted):
        events[row.name] += row.events
        visits[row.name] += row.visits  # a visit is of one day, so days add up
        by_day[row.day, row.source] += row.events
        with_country += row.with_country

    dropped_on: Counter[date] = Counter()
    drops: Counter[tuple[str, str]] = Counter()
    for drop in await session.scalars(select(AnalyticsDrop).where(AnalyticsDrop.day >= first)):
        dropped_on[drop.day] += drop.events
        drops[drop.source, drop.reason] += drop.events

    period = [first + timedelta(days=n) for n in range(days)]
    return HealthOut(
        collecting=ctx.enabled,
        first_day=first,
        last_day=today,
        events=[
            EventCount(
                name=spec.name,
                source=spec.source,
                events=events[spec.name],
                visits=visits[spec.name],
            )
            for spec in ctx.config.events
        ],
        days=[
            DayCount(
                day=day,
                web=by_day[day, "web"],
                server=by_day[day, "server"],
                dropped=dropped_on[day],
            )
            for day in period
        ],
        drops=[
            DropCount(source="web" if source == "web" else "server", reason=reason, events=count)
            for (source, reason), count in drops.most_common()
        ],
        cross_checks=[
            CrossCheckOut(
                web_event=check.web,
                server_event=check.server,
                web=events[check.web],
                server=events[check.server],
            )
            for check in ctx.config.cross_checks
        ],
        web_events_with_country=with_country,
        stored_events=(await session.execute(select(func.count()).select_from(E))).scalar_one(),
        max_stored_events=ctx.max_rows,
        storage_bytes=await _storage(session),
        totals_updated_at=await session.scalar(select(func.max(AnalyticsDay.rolled_at))),
    )


async def _storage(session: AsyncSession) -> int:
    sizes = [
        func.pg_total_relation_size(cast(literal(model.__tablename__), Text)) for model in TABLES
    ]
    return sum((await session.execute(select(*sizes))).one())
