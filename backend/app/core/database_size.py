"""How full the database is. Hosts limit it, and refuse every write that needs space once it is
reached: no bookings, no payments, no sign-ins, while the pages still open."""

from datetime import datetime

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.alerts import ErrorAlerts
from app.core.worker import Sessions

log = structlog.get_logger()

EARLY = 0.70  # reported once a week, on Mondays: there is time
LATE = 0.85  # reported every day


async def database_bytes(session: AsyncSession) -> int:
    size: int = (
        await session.execute(text("SELECT pg_database_size(current_database())"))
    ).scalar_one()
    return size


async def report_database_size(
    sessions: Sessions, alerts: ErrorAlerts, limit_mb: int, now: datetime
) -> bool:
    """Call it once a day. False: there was something to say, and the email could not be sent."""
    if not limit_mb:
        return True
    async with sessions() as session:
        used_mb = await database_bytes(session) // 1_000_000
    share = used_mb / limit_mb
    if share < EARLY:
        return True
    log.warning("database_filling", used_mb=used_mb, limit_mb=limit_mb)
    if share < LATE and now.weekday() != 0:
        return True
    return await alerts.report(
        "database_size",
        "The database is almost full" if share >= LATE else "The database is filling up",
        f"It holds {used_mb} MB of {limit_mb} MB ({share:.0%}). When it is full, nobody can book, "
        "pay or sign in until there is space again.\n\n"
        "What to do: docs/runbooks/incidents.md.",
    )
