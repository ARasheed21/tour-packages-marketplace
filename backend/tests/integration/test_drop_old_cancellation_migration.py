"""Migration 0024: the old cancellation text and the old setting go, and nothing else."""

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.modules.tours.models import TourStatus
from tests.factories import make_provider, make_tour
from tests.integration.test_audit_migration import _migrate


async def test_the_old_text_and_setting_go(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async def run(sql: str) -> Any:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql))
            return result.all() if result.returns_rows else None

    async with sessions() as s:
        tour = await make_tour(s, await make_provider(s), status=TourStatus.published)
        await s.commit()
    await _migrate(engine, "downgrade", "0023")
    try:
        await run("UPDATE tours SET cancellation_policy = 'No refunds, ever.'")
        await run(
            "INSERT INTO platform_settings (key, value)"
            " VALUES ('cancellation_cutoff_hours', '48'), ('max_images_per_tour', '7')"
        )
    finally:
        await _migrate(engine, "upgrade", "head")
    with pytest.raises(ProgrammingError):
        await run("SELECT cancellation_policy FROM tours")
    assert await run("SELECT id, status::text FROM tours") == [(tour.id, "published")]
    assert await run("SELECT key FROM platform_settings") == [("max_images_per_tour",)]
    # Down again, the column is back and empty.
    await _migrate(engine, "downgrade", "0023")
    try:
        assert await run("SELECT cancellation_policy FROM tours") == [(None,)]
    finally:
        await _migrate(engine, "upgrade", "head")
