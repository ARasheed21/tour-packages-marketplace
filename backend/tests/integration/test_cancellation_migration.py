"""Migration 0022: the live setting becomes the Flexible policy, for every tour and open booking."""

import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.modules.bookings.models import BookingStatus
from app.modules.tours.models import TourStatus
from app.modules.users.models import UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.integration.test_audit_migration import _migrate

Sessions = async_sessionmaker[AsyncSession]
S = BookingStatus

# name: status, days until the tour
BOOKINGS = {
    "waiting": (S.pending, 5),
    "coming": (S.accepted, 6),
    "started": (S.accepted, -1),
    "finished": (S.completed, -20),
    "by_traveler": (S.cancelled, 7),
    "by_admin": (S.cancelled, 8),
    "by_suspension": (S.cancelled, 9),
    "no_entry": (S.cancelled, 10),
}


@pytest.fixture
async def before_0022(engine: AsyncEngine, sessions: Sessions) -> AsyncIterator[dict[str, UUID]]:
    ids: dict[str, UUID] = {}
    async with sessions() as s:
        traveler, admin = await make_user(s), await make_user(s, role=UserRole.admin)
        tour = await make_tour(s, await make_provider(s), status=TourStatus.published)
        await make_tour(s, await make_provider(s))
        for name, (status, days) in BOOKINGS.items():
            date = await make_tour_date(s, tour, days_from_now=days)
            ids[name] = (await make_booking(s, traveler, tour, date, status=status)).id
        await s.commit()
    await _migrate(engine, "downgrade", "0021")
    entries = [
        ("by_traveler", traveler.id, None),
        ("by_admin", admin.id, None),
        ("by_suspension", admin.id, "traveler_suspended"),
    ]
    try:
        async with engine.begin() as conn:
            for name, actor, reason in entries:
                await conn.execute(
                    text(
                        "INSERT INTO audit_events (id, actor_id, actor_type, action, entity_type,"
                        " entity_id, reason) VALUES (:id, :actor, 'user', 'booking.cancelled',"
                        " 'booking', :entity, :reason)"
                    ),
                    {"id": uuid7(), "actor": actor, "entity": ids[name], "reason": reason},
                )
        yield ids
    finally:
        await _migrate(engine, "upgrade", "head")
        # The other tests expect the policy that comes from the setting's default.
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM platform_settings WHERE key = 'cancellation_cutoff_hours'")
            )
        await _migrate(engine, "downgrade", "0021")
        await _migrate(engine, "upgrade", "head")


async def _rows(engine: AsyncEngine, sql: str) -> list[Any]:
    async with engine.connect() as conn:
        return list((await conn.execute(text(sql))).all())


@pytest.mark.parametrize(
    ("setting", "rules", "words"),
    [
        (None, [(24, 0), (0, 100)], "until 24 hours before the start. After that, the full price."),
        (1, [(1, 0), (0, 100)], "until 1 hour before the start."),
        (48, [(48, 0), (0, 100)], "until 48 hours before the start."),
        (0, [(0, 0)], "Free cancellation until the start."),
    ],
)
async def test_everything_open_gets_the_rule_that_is_live(
    engine: AsyncEngine,
    before_0022: dict[str, UUID],
    setting: int | None,
    rules: list[tuple[int, int]],
    words: str,
) -> None:
    if setting is not None:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO platform_settings (key, value)"
                    " VALUES ('cancellation_cutoff_hours', CAST(:value AS jsonb))"
                ),
                {"value": json.dumps(setting)},
            )
    await _migrate(engine, "upgrade", "0022")

    ((policy_id, name, description, active, default),) = await _rows(
        engine, "SELECT id, name, description, is_active, is_default FROM cancellation_policies"
    )
    assert (name, active, default) == ("Flexible", True, True) and words in description
    stored = await _rows(
        engine,
        "SELECT min_hours_before, penalty_percent FROM cancellation_policy_rules"
        " ORDER BY min_hours_before DESC",
    )
    assert [tuple(r) for r in stored] == rules
    tours = await _rows(engine, "SELECT cancellation_policy_id FROM tours")
    assert len(tours) == 2 and {t[0] for t in tours} == {policy_id}

    found = {
        row.id: row
        for row in await _rows(
            engine,
            "SELECT id, cancellation_terms, free_cancellation, cancelled_by, penalty_percent,"
            " penalty_amount FROM bookings",
        )
    }
    copy = {
        "policy_id": str(policy_id),
        "name": "Flexible",
        "description": description,
        "rules": [{"min_hours_before": h, "penalty_percent": p} for h, p in rules],
    }
    who = {"by_traveler": "traveler", "by_admin": "admin", "by_suspension": "system"}
    for name in BOOKINGS:
        row = found[before_0022[name]]
        assert row.cancellation_terms == (copy if name in ("waiting", "coming") else None), name
        assert row.cancelled_by == who.get(name), name
        assert (row.free_cancellation, row.penalty_percent, row.penalty_amount) == (
            False,
            None,
            None,
        )

    # Back and forth again: the setting is still there, so the result is the same.
    await _migrate(engine, "downgrade", "0021")
    await _migrate(engine, "upgrade", "0022")
    again = await _rows(
        engine,
        "SELECT min_hours_before, penalty_percent FROM cancellation_policy_rules"
        " ORDER BY min_hours_before DESC",
    )
    assert [tuple(r) for r in again] == rules


async def test_the_checks_hold(engine: AsyncEngine, before_0022: dict[str, UUID]) -> None:
    await _migrate(engine, "upgrade", "0022")
    booking = "UPDATE bookings SET {} WHERE id = :id"
    coming, cancelled = before_0022["coming"], before_0022["by_admin"]
    refused = [
        (booking.format("cancelled_by = 'admin'"), coming),
        (booking.format("cancelled_by = 'nobody'"), cancelled),
        (booking.format("penalty_percent = 0, penalty_amount = 0"), coming),
        (booking.format("penalty_percent = 50"), cancelled),
        (booking.format("penalty_percent = 101, penalty_amount = 1"), cancelled),
        (booking.format("penalty_percent = 100, penalty_amount = total_price + 1"), cancelled),
        ("UPDATE cancellation_policies SET is_active = false WHERE id <> :id", coming),
        (
            "INSERT INTO cancellation_policies (id, name, description, is_default)"
            " VALUES (:id, 'Second', 'x', true)",
            uuid7(),
        ),
    ]
    async with engine.connect() as conn:
        for sql, id_ in refused:
            with pytest.raises(IntegrityError):
                await conn.execute(text(sql), {"id": id_})
            await conn.rollback()
        await conn.execute(
            text(booking.format("penalty_percent = 50, penalty_amount = 50")), {"id": cancelled}
        )
        await conn.rollback()
