"""The database is frozen, gone, or stops in the middle. `infra/failures` breaks the whole API the
same way, for longer."""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from typing import Annotated, Any

import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.alerts import ErrorAlerts
from app.core.config import get_settings
from app.core.db import (
    GOODBYE_SECONDS,
    create_engine_from_settings,
    create_sessionmaker,
    get_session,
)
from app.core.errors import register_exception_handlers
from app.gateway import GatewayConfig, GatewayPorts, SqlIdempotencyStore, idempotent
from tests.unit.gateway.helpers import bare_app, client

BUDGET = 0.5


class Way:
    """Between the app and the real database: it can freeze, or cut everything off."""

    def __init__(self) -> None:
        self.open = asyncio.Event()
        self.open.set()
        self._writers: list[asyncio.StreamWriter] = []

    async def start(self, host: str, port: int) -> int:
        self._to = (host, port)
        self._server = await asyncio.start_server(self._visitor, "127.0.0.1", 0)
        return int(self._server.sockets[0].getsockname()[1])

    async def _visitor(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        there, back = await asyncio.open_connection(*self._to)
        self._writers += [writer, back]
        await asyncio.gather(self._copy(reader, back), self._copy(there, writer))

    async def _copy(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(ConnectionError):
            while data := await reader.read(65536):
                await self.open.wait()
                writer.write(data)
        writer.close()

    def freeze(self) -> None:
        self.open.clear()

    def cut(self) -> None:
        self._server.close()
        for writer in self._writers:
            writer.close()

    def stop(self) -> None:
        self.open.set()
        self.cut()


@pytest.fixture
async def way() -> AsyncIterator[Way]:
    way = Way()
    yield way
    way.stop()


@pytest.fixture
async def broken(way: Way) -> AsyncIterator[AsyncEngine]:
    """The app's own engine, over that way."""
    url = make_url(get_settings().database_url)
    port = await way.start(url.host or "localhost", url.port or 5432)
    through = url.set(host="127.0.0.1", port=port).render_as_string(hide_password=False)
    engine = create_engine_from_settings(
        get_settings().model_copy(update={"database_url": through})
    )
    yield engine
    way.stop()
    await engine.dispose()


class Outbox:
    def __init__(self) -> None:
        self.subjects: list[str] = []

    async def send(self, to: str, subject: str, body: str) -> None:
        self.subjects.append(subject)


def _app(engine: AsyncEngine, *statements: str) -> tuple[FastAPI, Outbox]:
    sessions = create_sessionmaker(engine)
    store = SqlIdempotencyStore(sessions)
    app = bare_app(
        GatewayConfig(request_budget_seconds=BUDGET),
        GatewayPorts(principal_key=lambda r: "u1", idempotency=store),
    )
    register_exception_handlers(app)
    outbox = Outbox()
    app.state.error_alerts = ErrorAlerts("team@example.com", lambda: outbox, lambda: sessions)

    @app.get("/api/v1/asks")
    async def asks() -> dict[str, Any]:
        async with sessions() as session:
            for statement in statements or ("SELECT 1",):
                await session.execute(text(statement))
        return {"answer": "yes"}

    @app.post("/api/v1/keeps", dependencies=[idempotent("keeps")])
    async def keeps() -> None:
        app.state.running.set()
        async with sessions() as session:
            await session.execute(text("SELECT pg_sleep(5)"))

    app.state.running = asyncio.Event()
    return app, outbox


async def test_gone_is_a_clear_error_and_one_alert(way: Way, broken: AsyncEngine) -> None:
    app, outbox = _app(broken)
    async with client(app) as c:
        assert (await c.get("/api/v1/asks")).status_code == 200
        way.cut()
        for _ in range(2):  # the first had a connection already, the second has to connect
            r = await c.get("/api/v1/asks")
            assert (r.status_code, r.json()["error"]["code"]) == (503, "DB_UNAVAILABLE")
            assert r.headers["Retry-After"] == "5"
    assert outbox.subjects == ["The database can't be reached"]


async def test_frozen_while_the_request_waits_for_something_else(
    way: Way, broken: AsyncEngine
) -> None:
    """Its connection is in a transaction, and nobody waits for that connection any more."""
    app, _ = _app(broken)
    app.state.sessionmaker = create_sessionmaker(broken)

    @app.get("/api/v1/waits")
    async def waits(session: Annotated[AsyncSession, Depends(get_session)]) -> None:
        await session.execute(text("SELECT 1"))
        way.freeze()
        await asyncio.sleep(5)

    async with client(app) as c:
        started = time.monotonic()
        async with asyncio.timeout(4):
            assert (await c.get("/api/v1/waits")).status_code == 504
        assert time.monotonic() - started < BUDGET + GOODBYE_SECONDS + 0.5


async def test_frozen_is_answered_in_time(way: Way, broken: AsyncEngine) -> None:
    app, _ = _app(broken)
    async with client(app) as c:
        assert (await c.get("/api/v1/asks")).status_code == 200
        way.freeze()
        started = time.monotonic()
        r = await c.get("/api/v1/asks")
        took = time.monotonic() - started
        assert (r.status_code, r.json()["error"]["code"]) == (504, "TIMEOUT")
        assert took < BUDGET + GOODBYE_SECONDS + 0.4, took
        way.open.set()
        assert (await c.get("/api/v1/asks")).status_code == 200


async def test_frozen_with_an_idempotency_key_is_answered_in_time(
    way: Way, broken: AsyncEngine, engine: AsyncEngine
) -> None:
    app, _ = _app(broken)
    async with client(app) as c:
        request = asyncio.create_task(c.post("/api/v1/keeps", headers={"Idempotency-Key": "k1"}))
        await app.state.running.wait()
        way.freeze()
        started = time.monotonic()
        r = await request
        took = time.monotonic() - started
    assert r.status_code == 504
    assert took < BUDGET + GOODBYE_SECONDS + 0.4, took
    way.open.set()

    async def kept() -> object:
        async with async_sessionmaker(engine)() as session:
            return await session.scalar(text("SELECT count(*) FROM idempotency_records"))

    async with asyncio.timeout(3):  # the key is free again: the caller may retry
        while await kept():  # noqa: ASYNC110
            await asyncio.sleep(0.05)


async def test_the_server_ends_the_connection(broken: AsyncEngine) -> None:
    app, _ = _app(broken, "SELECT pg_terminate_backend(pg_backend_pid())")
    async with client(app) as c:
        r = await c.get("/api/v1/asks")
    assert (r.status_code, r.json()["error"]["code"]) == (503, "DB_UNAVAILABLE")


async def test_a_statement_that_postgres_stops_is_a_timeout(broken: AsyncEngine) -> None:
    app, outbox = _app(broken, "SET statement_timeout = 50", "SELECT pg_sleep(5)")
    async with client(app) as c:
        r = await c.get("/api/v1/asks")
    assert (r.status_code, r.json()["error"]["code"]) == (504, "TIMEOUT")
    assert outbox.subjects == []


async def test_other_database_errors_are_still_bugs(broken: AsyncEngine) -> None:
    app, _ = _app(broken, "SELECT 1 / 0")

    @app.get("/api/v1/twice")
    async def twice() -> None:
        raise IntegrityError("INSERT", None, Exception("duplicate"))

    async with client(app) as c:
        for path in ("asks", "twice"):
            r = await c.get(f"/api/v1/{path}")
            assert (r.status_code, r.json()["error"]["code"]) == (500, "INTERNAL_ERROR")


async def test_a_healthy_connection_still_says_goodbye(
    sessions: async_sessionmaker[AsyncSession], broken: AsyncEngine
) -> None:
    async with broken.connect() as connection:
        pid = (await connection.execute(text("SELECT pg_backend_pid()"))).scalar()
    await broken.dispose()
    async with sessions() as s, asyncio.timeout(2):
        there = text("SELECT count(*) FROM pg_stat_activity WHERE pid = :pid")
        while await s.scalar(there, {"pid": pid}):  # noqa: ASYNC110
            await asyncio.sleep(0.05)
