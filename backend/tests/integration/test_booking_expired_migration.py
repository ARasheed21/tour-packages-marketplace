"""Migration 0015: only the sweep's rejections become expired (Review focus 1)."""

import json
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.modules.bookings.models import BookingStatus
from app.modules.tours.models import TourStatus
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.integration.test_audit_migration import _migrate

Sessions = async_sessionmaker[AsyncSession]

SWEEP_NOTE = "The provider did not answer within 48 hours, so this request was closed."
# name -> (status, provider_note, audit entry as (actor is a user, reason) or None, expires)
CASES: dict[str, tuple[str, str | None, tuple[bool, str] | None, bool]] = {
    "swept": ("rejected", SWEEP_NOTE, (False, "no_answer"), True),
    # Retention removed its audit entry: the sweep's own note still tells.
    "swept_long_ago": ("rejected", SWEEP_NOTE, None, True),
    "said_no": ("rejected", "Fully booked.", (True, ""), False),
    "provider_suspended": (
        "rejected",
        "This provider is no longer available.",
        (True, "provider_suspended"),
        False,
    ),
    "still_waiting": ("pending", None, None, False),
    "cancelled": ("cancelled", None, None, False),
}


@pytest.fixture
async def before_0015(engine: AsyncEngine, sessions: Sessions) -> AsyncIterator[dict[str, UUID]]:
    """One booking of each kind, as 0014 left them, with their audit entries."""
    ids: dict[str, UUID] = {}
    async with sessions() as s:
        provider, traveler = await make_provider(s), await make_user(s)
        tour = await make_tour(s, provider, status=TourStatus.published)
        date = await make_tour_date(s, tour, capacity=100)
        for name, (status, note, _, _) in CASES.items():
            booking = await make_booking(
                s, traveler, tour, date, status=BookingStatus(status), provider_note=note
            )
            ids[name] = booking.id
        await s.commit()
        actor = provider.id
    await _migrate(engine, "downgrade", "0014")
    try:
        async with engine.begin() as conn:
            for name, (_, _, entry, _) in CASES.items():
                if entry is None:
                    continue
                by_user, reason = entry
                await conn.execute(
                    text(
                        "INSERT INTO audit_events (id, actor_id, actor_type, action, entity_type,"
                        " entity_id, changes, reason) VALUES (:id, :actor, :type,"
                        " 'booking.rejected', 'booking', :entity, CAST(:changes AS jsonb),"
                        " :reason)"
                    ),
                    {
                        "id": uuid7(),
                        "actor": actor if by_user else None,
                        "type": "user" if by_user else "system",
                        "entity": ids[name],
                        "changes": json.dumps({"status": ["pending", "rejected"]}),
                        "reason": reason or None,
                    },
                )
        yield ids
    finally:
        await _migrate(engine, "upgrade", "head")


async def _statuses(engine: AsyncEngine) -> dict[UUID, tuple[str, str | None]]:
    async with engine.begin() as conn:
        has_reason = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'bookings' AND column_name = 'expired_reason'"
                )
            )
        ).scalar_one()
        column = "expired_reason" if has_reason else "NULL"
        rows = (await conn.execute(text(f"SELECT id, status, {column} FROM bookings"))).all()
    return {row[0]: (row[1], row[2]) for row in rows}


async def test_only_unanswered_requests_expire_and_come_back(
    engine: AsyncEngine, before_0015: dict[str, UUID]
) -> None:
    await _migrate(engine, "upgrade", "0015")
    statuses = await _statuses(engine)
    for name, (status, _, _, expires) in CASES.items():
        expected = ("expired", "no_answer") if expires else (status, None)
        assert statuses[before_0015[name]] == expected, name

    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT entity_id, actor_id, actor_type, changes, reason FROM audit_events"
                    " WHERE action = 'booking.expired'"
                )
            )
        ).all()
    expired = {before_0015[n] for n, case in CASES.items() if case[3]}
    assert {row.entity_id for row in rows} == expired and len(rows) == len(expired)
    for row in rows:
        assert (row.actor_id, row.actor_type) == (None, "system")
        assert row.changes == {"status": ["rejected", "expired"]}
        assert row.reason == "migration_status_backfill"

    # Running the backfill twice changes nothing: nothing is rejected-and-swept any more.
    await _migrate(engine, "downgrade", "0014")
    statuses = await _statuses(engine)
    for name, (status, _, _, _) in CASES.items():
        assert statuses[before_0015[name]] == (status, None), name
    async with engine.begin() as conn:
        labels = (
            (await conn.execute(text("SELECT unnest(enum_range(NULL::booking_status))::text")))
            .scalars()
            .all()
        )
    assert labels == ["pending", "accepted", "rejected", "cancelled", "completed"]


async def test_the_checks_hold(engine: AsyncEngine, before_0015: dict[str, UUID]) -> None:
    await _migrate(engine, "upgrade", "0015")
    waiting = before_0015["still_waiting"]
    async with engine.connect() as conn:
        for sql in (
            "UPDATE bookings SET status = 'expired' WHERE id = :id",
            "UPDATE bookings SET expired_reason = 'no_answer' WHERE id = :id",
            "UPDATE bookings SET status = 'expired', expired_reason = 'bored' WHERE id = :id",
        ):
            with pytest.raises(Exception, match="ck_bookings_expired"):
                async with conn.begin():
                    await conn.execute(text(sql), {"id": waiting})
