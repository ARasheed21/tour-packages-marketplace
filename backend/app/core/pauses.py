"""Do something at most once in a while, over all copies of the API: whoever claims the pause does
it. Kept with the rate limits' counters, whose cleanup removes what is over."""

from sqlalchemy import text

from app.core.worker import Sessions

_KEY = "pause:"


async def claim(sessions: Sessions, name: str, seconds: float) -> bool:
    """Whether the pause was over. If so, a new one begins, and only one caller gets it."""
    async with sessions() as session, session.begin():
        claimed = await session.execute(
            text("""
                INSERT INTO rate_limit_counters (key, window_start, count, expires_at)
                VALUES (:key, 'epoch', 1, now() + make_interval(secs => :seconds))
                ON CONFLICT (key, window_start) DO UPDATE SET expires_at = excluded.expires_at
                WHERE rate_limit_counters.expires_at <= now()
                RETURNING 1
            """),
            {"key": _KEY + name, "seconds": float(seconds)},
        )
        return claimed.first() is not None


async def set_pause(sessions: Sessions, name: str, seconds: float) -> None:
    """The pause ends so many seconds from now, such as sooner because it didn't work out."""
    async with sessions() as session, session.begin():
        await session.execute(
            text("""
                UPDATE rate_limit_counters SET expires_at = now() + make_interval(secs => :seconds)
                WHERE key = :key
            """),
            {"key": _KEY + name, "seconds": float(seconds)},
        )
