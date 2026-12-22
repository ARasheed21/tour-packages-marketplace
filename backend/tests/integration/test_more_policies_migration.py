"""Migration 0023: Moderate and Strict, and no tour or open booking without a policy."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.modules.bookings.models import BookingStatus
from app.modules.tours.models import TourStatus
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.integration.test_audit_migration import _migrate

Sessions = async_sessionmaker[AsyncSession]
S = BookingStatus


async def _rows(engine: AsyncEngine, sql: str, **values: Any) -> list[Any]:
    async with engine.connect() as conn:
        return list((await conn.execute(text(sql), values)).all())


async def _run(engine: AsyncEngine, sql: str, **values: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(sql), values)


@pytest.fixture
async def before(engine: AsyncEngine, sessions: Sessions) -> AsyncIterator[dict[str, UUID]]:
    ids: dict[str, UUID] = {}
    async with sessions() as s:
        traveler, provider = await make_user(s), await make_provider(s)
        tour = await make_tour(s, provider, status=TourStatus.published)
        ids["tour"], ids["draft"] = tour.id, (await make_tour(s, provider)).id
        for name, status, days in (
            ("open", S.accepted, 5),
            ("kept", S.pending, 6),
            ("started", S.accepted, -1),
            ("over", S.completed, -9),
        ):
            date = await make_tour_date(s, tour, days_from_now=days)
            ids[name] = (await make_booking(s, traveler, tour, date, status=status)).id
        await s.commit()
    await _migrate(engine, "downgrade", "0022")
    # What a version without policies leaves behind while CP1 starts.
    await _run(engine, "UPDATE tours SET cancellation_policy_id = NULL")
    await _run(
        engine, "UPDATE bookings SET cancellation_terms = NULL WHERE id <> :kept", kept=ids["kept"]
    )
    try:
        yield ids
    finally:
        await _run(engine, "DELETE FROM bookings")
        await _run(engine, "DELETE FROM tours")
        await _migrate(engine, "downgrade", "0021")
        await _migrate(engine, "upgrade", "head")


RULES = (
    "SELECT p.name, r.min_hours_before, r.penalty_percent FROM cancellation_policies p"
    " JOIN cancellation_policy_rules r ON r.policy_id = p.id WHERE NOT p.is_default"
    " ORDER BY p.name, r.min_hours_before DESC"
)
MODERATE = [("Moderate", 168, 0), ("Moderate", 24, 50), ("Moderate", 0, 100)]
STRICT = [("Strict", 336, 0), ("Strict", 168, 50), ("Strict", 0, 100)]


async def test_both_directions(engine: AsyncEngine, before: dict[str, UUID]) -> None:
    await _migrate(engine, "upgrade", "0023")
    assert [tuple(r) for r in await _rows(engine, RULES)] == MODERATE + STRICT
    ((flexible,),) = await _rows(engine, "SELECT id FROM cancellation_policies WHERE is_default")
    tours = await _rows(engine, "SELECT cancellation_policy_id FROM tours")
    assert [t[0] for t in tours] == [flexible, flexible]
    terms = {
        row.id: row.cancellation_terms
        for row in await _rows(engine, "SELECT id, cancellation_terms FROM bookings")
    }
    assert terms[before["open"]] == terms[before["kept"]]  # the copy that 0022 and the API make
    assert terms[before["open"]]["policy_id"] == str(flexible)
    assert terms[before["started"]] is None and terms[before["over"]] is None

    # From here on a tour that is on the website has a policy. A draft may still lack one.
    unset = "UPDATE tours SET cancellation_policy_id = NULL WHERE id = :id"
    with pytest.raises(IntegrityError):
        await _run(engine, unset, id=before["tour"])
    await _run(engine, unset, id=before["draft"])

    # Back: a policy in use stays, because the tour needs it. The version before can handle it.
    await _run(
        engine,
        "UPDATE tours SET cancellation_policy_id ="
        " (SELECT id FROM cancellation_policies WHERE name = 'Strict') WHERE id = :id",
        id=before["tour"],
    )
    await _migrate(engine, "downgrade", "0022")
    assert [tuple(r) for r in await _rows(engine, RULES)] == STRICT
    await _run(engine, unset, id=before["tour"])  # the check is the old one again
    await _migrate(engine, "upgrade", "0023")
    assert [tuple(r) for r in await _rows(engine, RULES)] == MODERATE + STRICT


async def test_a_name_that_exists_is_left_alone(
    engine: AsyncEngine, before: dict[str, UUID]
) -> None:
    await _run(
        engine,
        "INSERT INTO cancellation_policies (id, name, description)"
        " VALUES (gen_random_uuid(), 'moderate', 'Ours.')",
    )
    await _migrate(engine, "upgrade", "0023")
    names = await _rows(engine, "SELECT name FROM cancellation_policies ORDER BY lower(name)")
    assert [n[0] for n in names] == ["Flexible", "moderate", "Strict"]
