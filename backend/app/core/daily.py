"""Things that happen once a day, remembered in the database: the server forgets everything else
whenever it sleeps. Days are UTC. Kept with the rate limits' counters, whose cleanup removes
them; a database crash may empty that table, and then something happens twice that day."""

from sqlalchemy import text

from app.core.worker import Sessions

_KEY = "daily:"


async def count_today(sessions: Sessions, name: str) -> int:
    """Count one more, and return how often that is today. Whoever gets 1 is the first."""
    async with sessions() as session, session.begin():
        count: int = (
            await session.execute(
                text("""
                    INSERT INTO rate_limit_counters (key, window_start, count, expires_at)
                    VALUES (
                        :key,
                        date_trunc('day', now(), 'UTC'),
                        1,
                        date_trunc('day', now(), 'UTC') + interval '24 hours'
                    )
                    ON CONFLICT (key, window_start)
                    DO UPDATE SET count = rate_limit_counters.count + 1
                    RETURNING count
                """),
                {"key": _KEY + name},
            )
        ).scalar_one()
    return count


async def forget_today(sessions: Sessions, name: str) -> None:
    """It didn't work out, so the next one is the first again."""
    async with sessions() as session, session.begin():
        await session.execute(
            text("DELETE FROM rate_limit_counters WHERE key = :key"), {"key": _KEY + name}
        )
