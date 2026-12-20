"""Migration 0016: every tour gets a zone and every date its instants (Review focus 1)."""

from collections.abc import AsyncIterator
from datetime import time
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.modules.bookings.models import BookingStatus
from app.modules.catalog.models import Destination
from app.modules.tours.models import TourStatus
from app.modules.tours.times import tour_times
from tests.factories import (
    make_booking,
    make_catalog,
    make_provider,
    make_tour,
    make_tour_date,
    make_user,
)
from tests.integration.test_audit_migration import _migrate

Sessions = async_sessionmaker[AsyncSession]

# name -> (destination country, duration, expected zone)
TOURS = {
    "egypt": ("EG", 1, "Africa/Cairo"),
    "dubai_3_days": ("AE", 3, "Asia/Dubai"),
    "tonga": ("TO", 1, "Pacific/Tongatapu"),
    "usa": ("US", 2, "UTC"),  # several zones: the provider has to choose
}


@pytest.fixture
async def before_0016(engine: AsyncEngine, sessions: Sessions) -> AsyncIterator[dict[str, UUID]]:
    """Tours in four countries with dates around today, as 0015 left them."""
    ids: dict[str, UUID] = {}
    async with sessions() as s:
        provider, traveler = await make_provider(s), await make_user(s)
        category, _ = await make_catalog(s)
        for name, (country, days, _) in TOURS.items():
            place = Destination(name=f"Place {name}", slug=f"place-{name}", country_code=country)
            s.add(place)
            await s.flush()
            tour = await make_tour(
                s,
                provider,
                status=TourStatus.published,
                category=category,
                destination=place,
                duration_days=days,
            )
            ids[name] = tour.id
            for offset in (-2, 5, 40, 180):
                date = await make_tour_date(s, tour, days_from_now=offset, capacity=20)
                if name == "tonga" and offset == 5:  # loses 4 hours to cancel: UTC+13
                    await make_booking(s, traveler, tour, date, status=BookingStatus.accepted)
        draft = await make_tour(s, provider, with_image=False, title="No place yet")
        draft.destination_id = None
        await s.commit()
        ids["draft"] = draft.id
    await _migrate(engine, "downgrade", "0015")
    try:
        yield ids
    finally:
        await _migrate(engine, "upgrade", "head")


async def test_every_tour_gets_a_zone_and_every_date_its_start(
    engine: AsyncEngine, before_0016: dict[str, UUID], capsys: pytest.CaptureFixture[str]
) -> None:
    await _migrate(engine, "upgrade", "0016")
    out = capsys.readouterr().out
    assert "0016: 5 tours got a time zone (2 of them UTC)" in out  # the US one and the draft
    assert "0016: 16 tour dates got a start time" in out
    assert "0016: 1 accepted bookings now have an earlier cancellation deadline" in out
    async with engine.begin() as conn:
        zones = dict((await conn.execute(text("SELECT id, time_zone FROM tours"))).all())
        assert zones[before_0016["draft"]] == "UTC"
        for name, (_, _, zone) in TOURS.items():
            assert zones[before_0016[name]] == zone, name
        assert set(
            (await conn.execute(text("SELECT default_start_time FROM tours"))).scalars()
        ) == {time(9)}
        rows = (
            await conn.execute(
                text(
                    "SELECT d.date, d.start_time, d.starts_at, d.ends_at, t.time_zone,"
                    " t.duration_days FROM tour_dates AS d JOIN tours AS t ON t.id = d.tour_id"
                )
            )
        ).all()
        assert len(rows) == 16
        for row in rows:  # Python and PostgreSQL agree on every date
            assert row.start_time == time(9)
            expected = tour_times(row.date, row.start_time, row.time_zone, row.duration_days)
            assert (row.starts_at, row.ends_at) == expected, row
        audit = (
            await conn.execute(
                text(
                    "SELECT entity_id, actor_id, changes FROM audit_events"
                    " WHERE action = 'tour.updated' AND reason = 'migration_tour_times'"
                )
            )
        ).all()
        assert {a.entity_id for a in audit} == set(before_0016.values())
        for entry in audit:
            assert entry.actor_id is None
            assert entry.changes["time_zone"] == [None, zones[entry.entity_id]]
        # Submitting now needs a zone.
        with pytest.raises(Exception, match="ck_tours_complete_for_review"):
            async with conn.begin_nested():
                await conn.execute(
                    text("UPDATE tours SET time_zone = NULL WHERE id = :id"),
                    {"id": before_0016["egypt"]},
                )

    await _migrate(engine, "downgrade", "0015")
    async with engine.begin() as conn:
        columns = (
            await conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns"
                    " WHERE table_name IN ('tours', 'tour_dates')"
                )
            )
        ).scalars()
        assert not {"time_zone", "default_start_time", "starts_at"} & set(columns)
