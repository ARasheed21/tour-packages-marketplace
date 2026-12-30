"""A migration must not hold up the site while it waits for a table that is being read."""

import asyncio
import os
import sys
import time

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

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


async def test_two_copies_that_start_together(engine: AsyncEngine) -> None:
    """On a new database, where the most can go wrong: one makes the tables, the other waits."""
    async with engine.connect() as conn:
        outside = await conn.execution_options(isolation_level="AUTOCOMMIT")
        await outside.execute(text("DROP DATABASE IF EXISTS tpm_two_copies WITH (FORCE)"))
        await outside.execute(text("CREATE DATABASE tpm_two_copies"))
    empty = create_async_engine(engine.url.set(database="tpm_two_copies"))
    try:
        await asyncio.gather(*(_start(empty) for _ in range(2)))
        assert await _revision(empty) == await _revision(engine)
    finally:
        await empty.dispose()
        async with engine.connect() as conn:
            outside = await conn.execution_options(isolation_level="AUTOCOMMIT")
            await outside.execute(text("DROP DATABASE tpm_two_copies WITH (FORCE)"))


async def _start(engine: AsyncEngine) -> None:
    """In a process of its own, as the container does it."""
    address = engine.url.render_as_string(hide_password=False)
    started = await asyncio.create_subprocess_exec(
        sys.executable, "scripts/migrate.py", cwd=BACKEND_DIR,
        env={**os.environ, "DATABASE_URL": address},
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )  # fmt: skip
    said, _ = await started.communicate()
    assert started.returncode == 0, said.decode()[-2000:]


async def test_it_waits_as_long_as_another_copy_needs(engine: AsyncEngine) -> None:
    """The other one's migration is no reason to give up, and costs none of the tries."""
    head = await _revision(engine)
    async with engine.connect() as other:
        await other.execute(text("SELECT pg_advisory_xact_lock(hashtext('migrations'))"))
        moving = asyncio.create_task(_move(engine, "upgrade", "head", 1))
        await asyncio.sleep(3.5)  # longer than one try waits for a table
        assert not moving.done()
    await moving
    assert await _revision(engine) == head


async def test_the_lock_outlives_a_long_migration(engine: AsyncEngine) -> None:
    """Hosts end a transaction in which nothing happens. The one with the lock waits like that."""
    head = await _revision(engine)
    limit = f'ALTER DATABASE "{engine.url.database}" SET idle_in_transaction_session_timeout'
    async with engine.connect() as reader:
        await reader.execute(READ)
        async with engine.begin() as conn:
            await conn.execute(text(f"{limit} = '1s'"))  # for connections made from now on
        try:
            moving = asyncio.create_task(_move(engine, "downgrade", "0031", 5))
            await asyncio.sleep(4)
            await reader.rollback()
            await moving
        finally:
            async with engine.begin() as conn:
                await conn.execute(text(f"{limit} = 0"))
            await _move(engine, "upgrade", "head", 5)
    assert await _revision(engine) == head
