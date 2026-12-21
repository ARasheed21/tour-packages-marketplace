"""Deadlines and database timeouts (GW§6.6, review focus 2)."""

import asyncio
import uuid
from typing import Annotated

from fastapi import Depends
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import create_engine_from_settings, statement_timeout_ms
from app.gateway import GatewayConfig
from app.modules.users.models import User
from tests.factories import make_user
from tests.unit.gateway.helpers import bare_app, client


async def test_a_cancelled_handler_rolls_back_and_frees_its_lock(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as s:
        user = await make_user(s)
        await s.commit()
    user_id = user.id
    app = bare_app(GatewayConfig(request_budget_seconds=0.3))

    async def session() -> object:
        async with sessions() as s:
            yield s

    @app.post("/api/v1/hold/{user_id}")
    async def hold(
        user_id: uuid.UUID, s: Annotated[AsyncSession, Depends(session)]
    ) -> dict[str, str]:
        row = await s.get(User, user_id, with_for_update=True)
        assert row is not None
        row.name = "Changed by a request that timed out"
        await s.flush()
        await asyncio.sleep(5)  # stuck while holding the row lock
        await s.commit()
        return {"ok": "never"}

    async with client(app) as c:
        r = await c.post(f"/api/v1/hold/{user_id}", content=b"")
    assert (r.status_code, r.json()["error"]["code"]) == (504, "TIMEOUT")
    async with sessions() as s:
        # A second request can lock the row at once, and the change was rolled back.
        await s.execute(text("SET LOCAL lock_timeout = '2s'"))
        row = (
            await s.execute(select(User).where(User.id == user_id).with_for_update())
        ).scalar_one()
        assert row.name != "Changed by a request that timed out"


async def test_statements_stop_a_second_before_the_request_budget() -> None:
    settings = get_settings().model_copy(update={"request_budget_seconds": 15.0})
    assert statement_timeout_ms(settings) == 14_000
    engine: AsyncEngine = create_engine_from_settings(settings)
    try:
        async with engine.connect() as conn:
            assert (await conn.execute(text("SHOW statement_timeout"))).scalar_one() == "14s"
    finally:
        await engine.dispose()


async def test_a_full_connection_pool_answers_server_busy() -> None:
    from sqlalchemy.exc import TimeoutError as PoolTimeout

    from app.core.errors import register_exception_handlers

    app = bare_app()
    register_exception_handlers(app)

    @app.get("/api/v1/pool")
    async def pool() -> None:
        raise PoolTimeout("QueuePool limit reached")

    async with client(app) as c:
        r = await c.get("/api/v1/pool")
    assert (r.status_code, r.json()["error"]["code"]) == (503, "SERVER_BUSY")
    assert r.headers["Retry-After"] == "2"
