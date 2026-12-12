"""What the container does with the database when it starts."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from scripts import migrate


@pytest.fixture
async def revision(engine: AsyncEngine) -> AsyncIterator[str]:
    """The current revision, put back afterwards."""
    async with engine.connect() as conn:
        current = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
    yield current
    await _set(engine, current)


async def _set(engine: AsyncEngine, revision: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE alembic_version SET version_num = :r"), {"r": revision})


async def test_an_older_version_starts_on_a_newer_database(
    engine: AsyncEngine, revision: str, capsys: pytest.CaptureFixture[str]
) -> None:
    await _set(engine, "9999")
    assert await asyncio.to_thread(migrate.main) == 0
    assert "ahead of this version (9999)" in capsys.readouterr().out
    assert await migrate.applied_revisions() == {"9999"}


async def test_a_known_database_is_upgraded_and_failures_are_not_hidden(
    revision: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    targets: list[str] = []

    def upgrade(_: object, target: str) -> None:
        targets.append(target)
        raise RuntimeError("a broken migration")

    monkeypatch.setattr(command, "upgrade", upgrade)
    with pytest.raises(RuntimeError, match="a broken migration"):
        await asyncio.to_thread(migrate.main)
    assert targets == ["head"]
