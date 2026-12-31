"""Keep start instants right when the time zone rules change (booking design B§8).

Countries change their clocks now and then, and a new `tzdata` release carries the new rules.
After a deploy with a new release, this recomputes `starts_at` and `ends_at` of every date that
hasn't started, a batch per tick, and then remembers the version. Its first run also aligns
dates that migration 0016 computed with the database's own rules.
"""

import uuid
from datetime import datetime
from typing import Any

import structlog
import tzdata  # type: ignore[import-untyped]
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.settings.models import PlatformSetting
from app.modules.tours.models import Tour, TourDate
from app.modules.tours.times import tour_times

log = structlog.get_logger()

Sessions = async_sessionmaker[AsyncSession]

# Internal rows: not platform settings, so the settings API never shows them.
VERSION_KEY = "_tzdata_version"
PROGRESS_KEY = "_tzdata_refresh"
BATCH = 500


async def _get(session: AsyncSession, key: str) -> Any:
    return await session.scalar(select(PlatformSetting.value).where(PlatformSetting.key == key))


async def refresh_tour_times(
    sessions: Sessions, now: datetime, version: str | None = None, batch: int = BATCH
) -> int:
    """Recompute up to `batch` dates that haven't started, if the rules changed. Returns how
    many dates moved. When another copy of the API is doing it, this one leaves it alone."""
    version = version or str(tzdata.IANA_VERSION)
    async with sessions() as session, session.begin():
        if await _get(session, VERSION_KEY) == version:
            return 0
        # Two at once would both save the version, and one of them would fail.
        alone = "SELECT pg_try_advisory_xact_lock(hashtextextended('tour-times-refresh', 0))"
        if not await session.scalar(text(alone)):
            return 0
        progress = await _get(session, PROGRESS_KEY) or {}
        after = progress.get("after_id") if progress.get("version") == version else None
        stmt = (
            select(TourDate, Tour.time_zone, Tour.duration_days)
            .join(Tour, Tour.id == TourDate.tour_id)
            .where(TourDate.starts_at > now, Tour.time_zone.is_not(None))
            .order_by(TourDate.id)
            .limit(batch)
            .with_for_update(of=TourDate, skip_locked=True)
        )
        if after is not None:
            stmt = stmt.where(TourDate.id > uuid.UUID(after))
        rows = (await session.execute(stmt)).all()
        moved = 0
        for item, zone, days in rows:
            assert zone is not None  # filtered above
            starts_at, ends_at = tour_times(item.date, item.start_time, zone, days)
            if (starts_at, ends_at) != (item.starts_at, item.ends_at):
                item.starts_at, item.ends_at = starts_at, ends_at
                moved += 1
        if len(rows) < batch:  # done: remember the version, forget the progress
            await session.merge(PlatformSetting(key=VERSION_KEY, value=version))
            await session.execute(
                delete(PlatformSetting).where(PlatformSetting.key == PROGRESS_KEY)
            )
        else:
            last = str(rows[-1][0].id)
            await session.merge(
                PlatformSetting(key=PROGRESS_KEY, value={"version": version, "after_id": last})
            )
    if moved:
        log.info("tour_times_refreshed", count=moved, tzdata=version)
    return moved
