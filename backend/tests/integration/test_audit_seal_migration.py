"""Migration 0012 numbers the existing entries in the order they were written."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from uuid6 import uuid7

from tests.integration.test_audit_migration import _migrate

# Ids in one order, times in another: the time decides.
WRITTEN = {"first": 3, "second": 2, "third": 1}  # hours ago


@pytest.fixture
async def before_0012(engine: AsyncEngine) -> AsyncIterator[dict[str, UUID]]:
    await _migrate(engine, "downgrade", "0011")
    ids = {name: uuid7() for name in reversed(WRITTEN)}
    try:
        async with engine.begin() as conn:
            for name, hours in WRITTEN.items():
                await conn.execute(
                    text(
                        "INSERT INTO audit_events (id, action, entity_type, created_at)"
                        " VALUES (:id, 'tour.approved', 'tour', now() - make_interval(hours => :h))"
                    ),
                    {"id": ids[name], "h": hours},
                )
        yield ids
    finally:
        await _migrate(engine, "downgrade", "0010")  # before the guard
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM audit_events"))
        await _migrate(engine, "upgrade", "head")


async def test_existing_entries_are_numbered_and_new_ones_follow(
    engine: AsyncEngine, before_0012: dict[str, UUID]
) -> None:
    await _migrate(engine, "upgrade", "0012")
    async with engine.begin() as conn:
        rows = dict((await conn.execute(text("SELECT id, seq FROM audit_events"))).all())
        assert [rows[before_0012[name]] for name in WRITTEN] == [1, 2, 3]
        new = await conn.execute(
            text(
                "INSERT INTO audit_events (id, action, entity_type)"
                " VALUES (gen_random_uuid(), 'tour.approved', 'tour') RETURNING seq"
            )
        )
        assert new.scalar_one() == 4
        chain = (await conn.execute(text("SELECT head_seq, anchor_seq FROM audit_chain"))).one()
        assert tuple(chain) == (0, 0)
    async with engine.connect() as conn:
        with pytest.raises(Exception, match="non-DEFAULT value"):
            await conn.execute(
                text(
                    "INSERT INTO audit_events (id, action, entity_type, seq)"
                    " VALUES (gen_random_uuid(), 'tour.approved', 'tour', 99)"
                )
            )
    # And back: the numbers go, the entries stay.
    await _migrate(engine, "downgrade", "0011")
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM audit_events"))).scalar_one() == 4
