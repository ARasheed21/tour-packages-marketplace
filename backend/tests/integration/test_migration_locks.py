"""A migration must not hold up the site while it waits for a table that is being read."""

import asyncio
import time

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import BACKEND_DIR

READ = text("SELECT count(*) FROM bookings")


async def _move(engine: AsyncEngine, direction: str, target: str, attempts: int) -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    config.attributes["database_url"] = engine.url.render_as_string(hide_password=False)
    config.attributes["configure_logger"] = False
    config.attributes["lock_attempts"] = attempts
    await asyncio.to_thread(getattr(command, direction), config, target)


async def _revision(engine: AsyncEngine) -> str:
    async with engine.connect() as conn:
        found: str = (
            await conn.execute(text("SELECT version_num FROM alembic_version"))
        ).scalar_one()
    return found


async def test_it_lets_others_pass_and_tries_again(engine: AsyncEngine) -> None:
    head = await _revision(engine)
    try:
        async with engine.connect() as reader:
            await reader.execute(READ)  # holds its lock until the end of the transaction
            moving = asyncio.create_task(_move(engine, "downgrade", "0031", 5))
            await asyncio.sleep(1)  # now it waits
            async with engine.connect() as visitor:
                started = time.monotonic()
                async with asyncio.timeout(10):
                    await visitor.execute(READ)
                waited = time.monotonic() - started
            assert not moving.done()
        await moving
        assert waited < 2.5
        assert await _revision(engine) == "0031"
    finally:
        await _move(engine, "upgrade", "head", 5)
    assert await _revision(engine) == head


async def test_it_gives_up_with_nothing_changed(engine: AsyncEngine) -> None:
    head = await _revision(engine)
    async with engine.connect() as reader:
        await reader.execute(READ)
        with pytest.raises(DBAPIError, match="lock timeout"):
            moving = asyncio.create_task(_move(engine, "downgrade", "0031", 1))
            done, _ = await asyncio.wait({moving}, timeout=10)
            if not done:  # it would wait as long as the reader reads
                await reader.rollback()
            await moving
    assert await _revision(engine) == head
