"""Keep the tables small, and the visit codes unguessable (N§7.1, N§8)."""

import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock_time

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.analytics.context import AnalyticsContext

Sessions = async_sessionmaker[AsyncSession]

BATCH = 5000  # rows per statement and transaction
SECONDS = 5.0  # a run starts no new batch after this


def months_before(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 - months
    return date(index // 12, index % 12 + 1, min(day.day, 28))


async def clean_up(
    sessions: Sessions,
    ctx: AnalyticsContext,
    now: datetime,
    *,
    batch: int = BATCH,
    seconds: float = SECONDS,
) -> int:
    """Delete old secrets, raw events, detailed totals and history. Returns how many rows.

    Raw events go only when their day is closed: its totals are final then. They go in batches
    until nothing is left to delete or the time is up; the next run goes on."""
    async with sessions() as session, session.begin():
        done = await ctx.salts.forget_old(session, now)
    deadline = time.monotonic() + seconds
    done += await _purge_events(sessions, ctx, now, batch, deadline)
    cutoff = months_before(now.date(), ctx.detail_months)
    kept = [spec.name for spec in ctx.config.rollups if not spec.detailed]

    async def totals(session: AsyncSession, limit: int) -> int:
        return await _delete(
            session,
            "analytics_rollups",
            "day < :cutoff AND NOT (rollup = ANY(:kept))",
            limit,
            cutoff=cutoff,
            kept=kept,
        )

    async def history(session: AsyncSession, limit: int) -> int:
        since = datetime.combine(cutoff, clock_time(0), UTC)
        return await _delete(
            session, "analytics_history", "valid_to < :cutoff", limit, cutoff=since
        )

    async def drops(session: AsyncSession, limit: int) -> int:
        return await _delete(session, "analytics_drops", "day < :cutoff", limit, cutoff=cutoff)

    for step in (totals, history, drops):
        done += await _in_batches(sessions, step, batch, deadline)
    return done


async def _purge_events(
    sessions: Sessions, ctx: AnalyticsContext, now: datetime, batch: int, deadline: float
) -> int:
    oldest_kept = now.date() - timedelta(days=ctx.raw_days)

    async def old(session: AsyncSession, limit: int) -> int:
        return await _delete_events(session, "day < :before", now, limit, before=oldest_kept)

    done = await _in_batches(sessions, old, batch, deadline)
    async with sessions() as session:
        rows = (await session.execute(text("SELECT count(*) FROM analytics_events"))).scalar_one()
    excess = rows - ctx.max_rows
    while excess > 0:
        async with sessions() as session, session.begin():
            gone = await _delete_events(session, "true", now, min(batch, excess))
        done += gone
        excess -= gone
        if not gone or time.monotonic() >= deadline:  # the rest are of open days, or next time
            break
    return done


async def _in_batches(
    sessions: Sessions, step: Callable[..., object], batch: int, deadline: float
) -> int:
    done = 0
    while True:
        async with sessions() as session, session.begin():
            gone: int = await step(session, batch)  # type: ignore[misc]
        done += gone
        if gone < batch or time.monotonic() >= deadline:
            return done


async def _delete(
    session: AsyncSession, table: str, where: str, limit: int, **values: object
) -> int:
    # ARRAY(…) runs once. As a plain subquery it could run again for every row, past the limit.
    result = await session.execute(
        text(
            f"DELETE FROM {table} WHERE ctid = ANY(ARRAY("
            f"SELECT ctid FROM {table} WHERE {where} LIMIT :n FOR UPDATE SKIP LOCKED)) RETURNING 1"
        ),
        {"n": limit, **values},
    )
    return len(result.all())


async def _delete_events(
    session: AsyncSession, where: str, now: datetime, limit: int, **values: object
) -> int:
    """The oldest raw events of closed days. A day without any left is marked."""
    result = await session.execute(
        text(
            "DELETE FROM analytics_events WHERE ctid = ANY(ARRAY("
            "SELECT e.ctid FROM analytics_events e JOIN analytics_days d USING (day) "
            f"WHERE d.closed_at IS NOT NULL AND {where} ORDER BY e.day LIMIT :n "
            "FOR UPDATE OF e SKIP LOCKED)) RETURNING day"
        ),
        {"n": limit, **values},
    )
    days = [row.day for row in result]
    if days:
        await session.execute(
            text(
                "UPDATE analytics_days d SET purged_at = :now WHERE d.day = ANY(:days) "
                "AND NOT EXISTS (SELECT 1 FROM analytics_events e WHERE e.day = d.day)"
            ),
            {"now": now, "days": sorted(set(days))},
        )
    return len(days)
