from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.search.tables import SearchTables

ANSWER_DAYS = 30  # the privacy page says so
USAGE_DAYS = 400


async def clean_up(
    sessions: async_sessionmaker[AsyncSession], tables: SearchTables, now: datetime
) -> int:
    """Forget what visitors typed, and old daily counts. Returns how many rows went."""
    old_answers = tables.answers.c.created_at < now - timedelta(days=ANSWER_DAYS)
    old_days = tables.usage.c.day < now.astimezone(UTC).date() - timedelta(days=USAGE_DAYS)
    deleted = 0
    async with sessions() as session, session.begin():
        for table, old in ((tables.answers, old_answers), (tables.usage, old_days)):
            gone = delete(table).where(old).returning(1).cte()
            deleted += await session.scalar(select(func.count()).select_from(gone)) or 0
    return deleted
