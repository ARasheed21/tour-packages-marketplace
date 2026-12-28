"""What visitors searched for and did not find, for admins."""

from datetime import UTC, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession

from app.models_registry import SEARCH_TABLES
from app.modules.tour_search.schemas import NotFoundOut, SearchReportOut
from app.search_config import DAY_LIMIT_NEURONS

_SENTENCES = 20


async def report(session: AsyncSession, now: datetime, days: int) -> SearchReportOut:
    """Today and the days before it, by the UTC days in which the AI's allowance is counted."""
    today = now.astimezone(UTC).date()
    first = today - timedelta(days=days - 1)
    u = SEARCH_TABLES.usage.c
    totals = (
        await session.execute(
            select(
                func.coalesce(func.sum(u.searches), 0).label("searches"),
                func.coalesce(func.sum(u.without_ai), 0).label("without_ai"),
                func.coalesce(func.sum(u.found_nothing), 0).label("found_nothing"),
                func.coalesce(func.sum(u.neurons).filter(u.day == today), 0).label("neurons"),
            ).where(u.day >= first)
        )
    ).one()
    return SearchReportOut(
        days=days,
        searches=totals.searches,
        without_ai=totals.without_ai,
        found_nothing=totals.found_nothing,
        neurons_today=float(totals.neurons),
        neurons_per_day=DAY_LIMIT_NEURONS,
        not_found=await _not_found(session, datetime.combine(first, time(), UTC)),
    )


async def _not_found(session: AsyncSession, since: datetime) -> list[NotFoundOut]:
    """A sentence has a row for each month and version of the AI: its last answer counts."""
    a = SEARCH_TABLES.answers.c
    newest_first = func.array_agg(aggregate_order_by(a.results, a.last_used_at.desc()))
    searches = func.sum(a.hits)
    stmt = (
        select(a.sentence, searches.label("searches"))
        .where(a.last_used_at >= since, a.results.is_not(None))
        .group_by(a.sentence)
        .having(newest_first[1] == 0)
        .order_by(searches.desc(), a.sentence)
        .limit(_SENTENCES)
    )
    return [NotFoundOut.model_validate(row) for row in await session.execute(stmt)]
