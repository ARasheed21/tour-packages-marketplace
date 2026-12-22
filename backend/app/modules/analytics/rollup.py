"""Daily totals from raw events (N§8). A day is always computed again from the start, so doing
it twice, or two servers at once, gives the same rows."""

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import (
    Boolean,
    ColumnElement,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    Uuid,
    case,
    cast,
    delete,
    func,
    insert,
    literal,
    null,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.analytics import COLUMN_DIMENSIONS, AnalyticsConfig, RollupSpec
from app.modules.analytics.context import AnalyticsContext
from app.modules.analytics.models import AnalyticsDay, AnalyticsEvent, AnalyticsRollup
from app.modules.analytics.visits import closes_at

DAYS_PER_RUN = 7
MAX_VISIT_EVENTS = 300  # a busier visit is not a person
LOCK = 0x616E  # the first half of our advisory locks; the second is the day

E = AnalyticsEvent


async def roll_up_days(
    sessions: async_sessionmaker[AsyncSession],
    ctx: AnalyticsContext,
    now: datetime,
    limit: int = DAYS_PER_RUN,
) -> int:
    """Compute every open day, oldest first, at most `limit`. Returns how many."""
    async with sessions() as session:
        days = await open_days(session, now.date())
    done = 0
    for day in days[:limit]:
        async with sessions() as session, session.begin():
            done += await roll_up_day(session, ctx.config, day, now)
    return done


async def open_days(session: AsyncSession, today: date) -> list[date]:
    """From the day after the last closed one until today. Days close in order."""
    last_closed = await session.scalar(
        select(func.max(AnalyticsDay.day)).where(AnalyticsDay.closed_at.is_not(None))
    )
    if last_closed is not None:
        first = last_closed + timedelta(days=1)
    else:
        first = await session.scalar(select(func.min(E.day))) or today
    return [first + timedelta(days=n) for n in range((today - first).days + 1)]


async def roll_up_day(
    session: AsyncSession, config: AnalyticsConfig, day: date, now: datetime
) -> bool:
    """Replace the day's totals, and close it 48 hours after its end. False when it is closed
    already: it is final, and its raw events may be gone. The caller commits."""
    # Until the commit, a second run of the same day waits here, and then does it again.
    await session.execute(select(func.pg_advisory_xact_lock(LOCK, day.toordinal())))
    closed = await session.scalar(select(AnalyticsDay.closed_at).where(AnalyticsDay.day == day))
    if closed is not None:
        return False
    await session.execute(delete(AnalyticsRollup).where(AnalyticsRollup.day == day))
    for spec in config.rollups:
        groups = [(name,) for name in spec.dims] if spec.separate else [spec.dims]
        for dims in groups:
            await session.execute(_totals(config, spec, dims, day))
    count = select(func.count()).select_from(E).where(E.day == day)
    values = {
        "rolled_at": now,
        "closed_at": now if now >= closes_at(day) else None,
        "events": (await session.execute(count)).scalar_one(),
    }
    await session.execute(
        pg_insert(AnalyticsDay)
        .values(day=day, **values)
        .on_conflict_do_update(index_elements=["day"], set_=values)
    )
    return True


def _prop(name: str) -> ColumnElement[str]:
    found: ColumnElement[str] = E.props[name].astext
    return found


def _dimension(config: AnalyticsConfig, name: str) -> ColumnElement[Any]:
    """The event's value for this dimension as text, or null."""
    if name in config.buckets:
        buckets = config.buckets[name]
        number = cast(_prop(buckets.prop), Numeric)
        return case(
            *((number < high, label) for _, high, label in _with_floor(buckets.labels())),
            else_=case((number.is_not(None), buckets.labels()[-1][2]), else_=null()),
        )
    if name in COLUMN_DIMENSIONS:
        return cast(getattr(E, name), Text)
    return _prop(name)


def _with_floor(
    labels: Sequence[tuple[int, int | None, str]],
) -> list[tuple[int, int, str | None]]:
    """Upper bounds, lowest first; what is below the first bucket gets none."""
    first = labels[0][0]
    found: list[tuple[int, int, str | None]] = [(first, first, None)]
    found += [(low, high, label) for low, high, label in labels if high is not None]
    return found


def _totals(config: AnalyticsConfig, spec: RollupSpec, dims: tuple[str, ...], day: date) -> Any:
    """INSERT … SELECT for one kind of total. Every value is a bound parameter."""
    busy = (
        select(E.visit)
        .where(E.day == day, E.visit.is_not(None))
        .group_by(E.visit)
        .having(func.count() > MAX_VISIT_EVENTS)
    )
    owner = E.owner_id if spec.by else cast(null(), Uuid)
    subject = E.subject_id if spec.by == "subject" else cast(null(), Uuid)
    conditions = [
        E.day == day,
        E.name.in_(spec.events),
        or_(E.visit.is_(None), E.visit.not_in(busy)),
        # An event that showed nothing has no mark, and counts.
        *(func.coalesce(cast(_prop(f"{n}_current"), Boolean), True) for n in spec.current),
    ]
    if spec.by:
        conditions.append(E.owner_id.is_not(None))
    # The dimensions first, in a query of their own: grouping repeats their expressions, and
    # repeated parameters are different ones to the database.
    rows = (
        select(
            E.name.label("event"),
            E.visit.label("visit"),
            owner.label("owner_id"),
            subject.label("subject_id"),
            (cast(_prop(spec.value), Numeric) if spec.value else cast(null(), Numeric)).label(
                "value"
            ),
            *(_dimension(config, name).label(f"d_{name}") for name in dims),
        )
        .where(*conditions)
        .subquery()
    )
    groups = [rows.c.event, rows.c.owner_id, rows.c.subject_id, *(rows.c[f"d_{d}"] for d in dims)]
    pairs = [part for d in dims for part in (cast(literal(d), Text), rows.c[f"d_{d}"])]
    named = func.jsonb_build_object(*pairs, type_=JSONB)
    identity = cast(func.jsonb_build_array(rows.c.owner_id, rows.c.subject_id, named), Text)
    key = func.substring(func.sha256(func.convert_to(identity, "UTF8")), 1, 16, type_=LargeBinary)
    totals = select(
        cast(literal(day), AnalyticsRollup.day.type),
        cast(literal(spec.name), Text),
        rows.c.event,
        key,
        rows.c.owner_id,
        rows.c.subject_id,
        named,
        cast(func.count(), Integer),
        cast(func.count(rows.c.visit.distinct()), Integer),
        func.sum(rows.c.value),
    ).group_by(*groups)
    names = ["day", "rollup", "event", "key", "owner_id", "subject_id", "dims"]
    columns = [*names, "events", "visits", "value"]  # in the order of the select
    return insert(AnalyticsRollup).from_select(columns, totals, include_defaults=False)
