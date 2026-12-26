"""Migration 0036: the search tables, down and up again on a database that has entries."""

import pytest
from sqlalchemy import func, insert, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.models_registry import SEARCH_TABLES
from app.modules.tours.models import Tour
from app.search_config import DIMENSIONS
from tests.factories import make_provider, make_tour
from tests.integration.test_audit_migration import _migrate

ENTRIES = SEARCH_TABLES.entries
ENTRY = {"collection": "tours", "model": "m", "doc_id": "1", "part": 0, "fingerprint": "f" * 32,
         "words": "camp"}  # fmt: skip


async def test_tours_survive_both_directions(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as s:
        tour = await make_tour(s, await make_provider(s), with_image=False)
        await s.execute(insert(ENTRIES).values(ENTRY))
        await s.commit()
    try:
        await _migrate(engine, "downgrade", "0035")
        async with engine.connect() as conn:
            assert await conn.scalar(text("SELECT to_regclass('search_entries')")) is None
        await _migrate(engine, "upgrade", "head")
        async with sessions() as s:
            assert await s.get(Tour, tour.id) is not None
            assert await s.scalar(select(func.count()).select_from(ENTRIES)) == 0
    finally:
        await _migrate(engine, "upgrade", "head")


async def test_numbers_come_back_as_they_were_stored(db_session: AsyncSession) -> None:
    stored = [0.5, -0.25, 1e-7, *([0.125] * (DIMENSIONS - 3))]
    await db_session.execute(insert(ENTRIES).values(ENTRY | {"embedding": stored}))
    await db_session.execute(insert(ENTRIES).values(ENTRY | {"part": 1}))
    rows = await db_session.scalars(select(ENTRIES.c.embedding).order_by(ENTRIES.c.part))
    first, second = rows.all()
    assert first == pytest.approx(stored, abs=1e-6)
    assert second is None
    distance = select(text("embedding <=> embedding")).select_from(ENTRIES).limit(1)
    assert await db_session.scalar(distance) == pytest.approx(0, abs=1e-6)


async def test_another_number_of_dimensions_is_refused(db_session: AsyncSession) -> None:
    with pytest.raises(DBAPIError):
        await db_session.execute(insert(ENTRIES).values(ENTRY | {"embedding": [1.0, 2.0]}))
