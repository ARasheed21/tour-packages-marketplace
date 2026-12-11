from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.main import create_app


@pytest.fixture
async def client_with_bad_db() -> AsyncIterator[AsyncClient]:
    settings = get_settings().model_copy(
        update={"database_url": "postgresql+asyncpg://tpm:tpm@127.0.0.1:1/nope"}
    )
    app = create_app(settings)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_ready_when_db_up(client: AsyncClient) -> None:
    r = await client.get("/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready"}


async def test_ready_when_db_down(client_with_bad_db: AsyncClient) -> None:
    r = await client_with_bad_db.get("/ready")
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "DB_UNAVAILABLE"


async def test_pg_trgm_extension_installed(db_session: AsyncSession) -> None:
    result = await db_session.execute(text("select 1 from pg_extension where extname='pg_trgm'"))
    assert result.scalar() == 1


async def test_writes_are_rolled_back_between_tests_part1(db_session: AsyncSession) -> None:
    await db_session.execute(text("create table if not exists _t (x int)"))
    await db_session.execute(text("insert into _t values (1)"))
    await db_session.commit()  # service-style commit must stay inside the test transaction


async def test_writes_are_rolled_back_between_tests_part2(db_session: AsyncSession) -> None:
    exists = await db_session.execute(text("select to_regclass('_t')"))
    assert exists.scalar() is None
