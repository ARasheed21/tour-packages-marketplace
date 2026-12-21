"""Rate-limit stores (GW§6.7): memory and Postgres count the same."""

from collections.abc import AsyncIterator

import pytest
from limits import parse
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.gateway import MemoryStore, PostgresStore, RateLimitedError, RateLimiter, RatePolicy
from app.modules.gateway_admin.models import RateLimitCounter


@pytest.fixture
async def pg(engine: AsyncEngine) -> AsyncIterator[PostgresStore]:
    sessions: async_sessionmaker[AsyncSession] = async_sessionmaker(engine)
    yield PostgresStore(sessions)
    async with sessions() as s:
        await s.execute(delete(RateLimitCounter))
        await s.commit()


async def test_both_stores_count_the_same_sequence(pg: PostgresStore) -> None:
    item = parse("3/minute")
    memory = MemoryStore()
    for key in ("a", "a", "b", "a", "a", "b"):
        mine, theirs = await memory.hit(item, key, "fixed"), await pg.hit(item, key, "fixed")
        assert (mine.allowed, mine.remaining) == (theirs.allowed, theirs.remaining), key
        assert abs(mine.reset_at - theirs.reset_at) <= 60


async def test_the_limiter_works_on_postgres(pg: PostgresStore) -> None:
    limiter = RateLimiter(store=pg)
    policy = RatePolicy("pg", "2/minute")
    await limiter.hit(policy, "x")
    await limiter.hit(policy, "x")
    with pytest.raises(RateLimitedError):
        await limiter.hit(policy, "x")
