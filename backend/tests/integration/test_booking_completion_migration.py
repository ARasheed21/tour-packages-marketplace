"""Migration 0017: completed bookings learn when and by whom; no-shows go back on downgrade."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.modules.bookings.models import BookingStatus
from app.modules.tours.models import TourStatus
from app.modules.users.models import UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.integration.test_audit_migration import _migrate

Sessions = async_sessionmaker[AsyncSession]
WHEN = datetime(2026, 11, 2, 9, 30, tzinfo=UTC)


@pytest.fixture
async def before_0017(engine: AsyncEngine, sessions: Sessions) -> AsyncIterator[dict[str, UUID]]:
    """Completed bookings as 0016 left them: one by the provider and one by an admin, with
    audit entries, and one whose entry retention removed."""
    ids: dict[str, UUID] = {}
    async with sessions() as s:
        provider, traveler = await make_provider(s), await make_user(s)
        admin = await make_user(s, role=UserRole.admin)
        tour = await make_tour(s, provider, status=TourStatus.published)
        for offset, name in enumerate(("by_provider", "by_admin", "no_entry", "accepted")):
            date = await make_tour_date(s, tour, days_from_now=-30 - offset)
            status = BookingStatus.accepted if name == "accepted" else BookingStatus.completed
            ids[name] = (await make_booking(s, traveler, tour, date, status=status)).id
        await s.commit()
        actors = {"by_provider": provider.id, "by_admin": admin.id}
    await _migrate(engine, "downgrade", "0016")
    try:
        async with engine.begin() as conn:
            for name, actor in actors.items():
                await conn.execute(
                    text(
                        "INSERT INTO audit_events (id, actor_id, actor_type, action, entity_type,"
                        " entity_id, changes, created_at) VALUES (:id, :actor, 'user',"
                        " 'booking.completed', 'booking', :entity, CAST(:changes AS jsonb), :at)"
                    ),
                    {
                        "id": uuid7(),
                        "actor": actor,
                        "entity": ids[name],
                        "changes": json.dumps({"status": ["accepted", "completed"]}),
                        "at": WHEN,
                    },
                )
        yield ids
    finally:
        await _migrate(engine, "upgrade", "head")


async def test_completed_bookings_get_their_moment_and_no_shows_go_back(
    engine: AsyncEngine, before_0017: dict[str, UUID]
) -> None:
    await _migrate(engine, "upgrade", "0017")
    async with engine.begin() as conn:
        rows = (
            await conn.execute(text("SELECT id, status, completed_at, completed_by FROM bookings"))
        ).all()
        found = {row.id: (row.status, row.completed_at, row.completed_by) for row in rows}
        assert found[before_0017["by_provider"]] == ("completed", WHEN, "provider")
        assert found[before_0017["by_admin"]] == ("completed", WHEN, "admin")
        status, at, by = found[before_0017["no_entry"]]
        assert (status, by) == ("completed", "provider") and at is not None
        assert found[before_0017["accepted"]] == ("accepted", None, None)
        await conn.execute(
            text(
                "UPDATE bookings SET status = 'no_show', completed_at = now(),"
                " completed_by = 'provider' WHERE id = :id"
            ),
            {"id": before_0017["accepted"]},
        )

    await _migrate(engine, "downgrade", "0016")
    async with engine.begin() as conn:
        status = (
            await conn.execute(
                text("SELECT status FROM bookings WHERE id = :id"),
                {"id": before_0017["accepted"]},
            )
        ).scalar_one()
        labels = (
            (await conn.execute(text("SELECT unnest(enum_range(NULL::booking_status))::text")))
            .scalars()
            .all()
        )
    assert status == "accepted"
    assert "no_show" not in labels and "expired" in labels
