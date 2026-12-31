"""New time zone rules move the dates that haven't started (B2.6)."""

from datetime import timedelta

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.modules.settings.models import PlatformSetting
from app.modules.settings.service import load_settings
from app.modules.tours.models import TourDate
from app.modules.tours.refresh import PROGRESS_KEY, VERSION_KEY, refresh_tour_times
from tests.factories import make_provider, make_tour, make_tour_date

Sessions = async_sessionmaker[AsyncSession]


async def _setting(sessions: Sessions, key: str) -> object:
    async with sessions() as s:
        return await s.scalar(select(PlatformSetting.value).where(PlatformSetting.key == key))


async def test_a_new_version_recomputes_dates_a_batch_at_a_time(sessions: Sessions) -> None:
    async with sessions() as s:
        provider = await make_provider(s)
        tour = await make_tour(s, provider, time_zone="Africa/Cairo")
        future = [(await make_tour_date(s, tour, days_from_now=d)).id for d in (3, 4, 5)]
        past = (await make_tour_date(s, tour, days_from_now=-3)).id
        # As if the rules had changed: every date is an hour off.
        await s.execute(
            update(TourDate).values(
                starts_at=TourDate.starts_at + timedelta(hours=1),
                ends_at=TourDate.ends_at + timedelta(hours=1),
            )
        )
        await s.commit()

    now = utc_now()
    assert await refresh_tour_times(sessions, now, "2099a", batch=2) == 2
    assert await _setting(sessions, VERSION_KEY) is None  # not done yet
    assert await refresh_tour_times(sessions, now, "2099a", batch=2) == 1
    assert await _setting(sessions, VERSION_KEY) == "2099a"
    assert await _setting(sessions, PROGRESS_KEY) is None
    assert await refresh_tour_times(sessions, now, "2099a", batch=2) == 0  # nothing to do

    async with sessions() as s:
        dates = {d.id: d for d in (await s.execute(select(TourDate))).scalars()}
        for date_id in future:  # 00:00 in Cairo is 22:00 UTC the day before
            assert dates[date_id].starts_at.hour == 22
        assert dates[past].starts_at.hour == 23  # history stays as it was
        # The internal rows don't disturb the platform settings.
        assert (await load_settings(s)).pending_booking_expiry_hours == 48

    # The next release starts again from the first date.
    assert await refresh_tour_times(sessions, now, "2099b") == 0
    assert await _setting(sessions, VERSION_KEY) == "2099b"


async def test_two_at_once_dont_meet(sessions: Sessions) -> None:
    """Two copies of the API run the jobs in the same moment, for the first time. Both would save
    the version, and one would fail."""
    now = utc_now()
    other_copy = "SELECT pg_advisory_xact_lock(hashtextextended('tour-times-refresh', 0))"
    async with sessions() as first:
        await first.execute(text(other_copy))
        assert await refresh_tour_times(sessions, now, "2099a") == 0
        assert await _setting(sessions, VERSION_KEY) is None  # left to the other one
    await refresh_tour_times(sessions, now, "2099a")
    assert await _setting(sessions, VERSION_KEY) == "2099a"
