"""Rate-limit stores (GW§6.7): memory and Postgres count the same."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from limits import parse
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import create_counts_engine
from app.gateway import MemoryStore, PostgresStore, RateLimitedError, RateLimiter, RatePolicy
from app.gateway.ratelimit import Count
from app.modules.gateway_admin.models import RateLimitCounter


@pytest.fixture
async def pg(engine: AsyncEngine) -> AsyncIterator[PostgresStore]:
    counts = create_counts_engine(get_settings())
    yield PostgresStore(async_sessionmaker(counts), secret=b"of the test")
    await counts.dispose()
    async with AsyncSession(engine) as s:
        await s.execute(delete(RateLimitCounter))
        await s.commit()


async def test_both_stores_count_the_same_sequence(pg: PostgresStore) -> None:
    item = parse("3/minute")
    memory = MemoryStore()
    for key in ("a", "a", "b", "a", "a", "b"):
        count = [Count(item, key, "fixed")]
        [mine], [theirs] = await memory.hit_all(count), await pg.hit_all(count)
        assert (mine.allowed, mine.remaining) == (theirs.allowed, theirs.remaining), key
        assert abs(mine.reset_at - theirs.reset_at) <= 60


async def test_two_copies_allow_as_much_as_one(pg: PostgresStore) -> None:
    copies = [RateLimiter(store=pg), RateLimiter(store=pg)]
    policy = RatePolicy("pg", "5/hour", shared=True)
    answers = await asyncio.gather(*(copies[i % 2].allows(policy, "x") for i in range(20)))
    assert sum(answers) == 5


async def test_several_limits_in_one_statement(pg: PostgresStore) -> None:
    """In their order, and the ones after a refusal aren't counted."""
    one, two, three = (
        Count(parse(limit), name, "fixed")
        for name, limit in (("one", "9/hour"), ("two", "1/hour"), ("three", "9/hour"))
    )
    first = await pg.hit_all([one, two, three])
    assert [(w.allowed, w.remaining) for w in first] == [(True, 8), (True, 0), (True, 8)]
    second = await pg.hit_all([one, two, three])
    assert [(w.allowed, w.remaining) for w in second] == [(True, 7), (False, 0)]
    [third] = await pg.hit_all([three])
    assert third.remaining == 7


async def test_who_was_counted_can_not_be_read(pg: PostgresStore, engine: AsyncEngine) -> None:
    await RateLimiter(store=pg).hit(
        RatePolicy("login", "5/hour", shared=True), "203.0.113.7", "mona@example.com"
    )
    async with AsyncSession(engine) as session:
        [key] = await session.scalars(select(RateLimitCounter.key))
    assert key.startswith("login:")
    assert "mona" not in key and "203.0" not in key


async def test_a_very_long_name_is_counted_too(pg: PostgresStore) -> None:
    """Such a key doesn't fit into the index. A count that fails would be no limit at all."""
    limiter = RateLimiter(store=pg)
    policy = RatePolicy("login", "1/hour", shared=True)
    noise = "".join(chr(33 + (i * i) % 90) for i in range(200_000))
    assert await limiter.allows(policy, noise)
    [window] = await pg.hit_all([Count(policy.items[0], f"login/{noise}", "fixed")])
    assert not window.allowed


async def test_plain_counts(pg: PostgresStore) -> None:
    assert await pg.count("failed/a", 3600) == 0
    assert [await pg.add("failed/a", 3600) for _ in range(3)] == [1, 2, 3]
    assert (await pg.count("failed/a", 3600), await pg.count("failed/b", 3600)) == (3, 0)


async def test_a_busy_database_is_not_waited_for(pg: PostgresStore, engine: AsyncEngine) -> None:
    """Then the copy counts for itself: more than one limit for everybody, but never none."""
    pg.patience = 0.3
    limiter = RateLimiter(store=pg)
    policy = RatePolicy("login", "2/hour", shared=True)
    async with engine.begin() as other:
        await other.execute(text("LOCK TABLE rate_limit_counters IN ACCESS EXCLUSIVE MODE"))
        async with asyncio.timeout(3):
            answers = [await limiter.allows(policy, "x") for _ in range(3)]
    assert answers == [True, True, False]


async def test_counting_needs_no_connection_of_the_request(engine: AsyncEngine) -> None:
    """A request that is counted often holds one already. If it needed a second one of the same
    pool, enough of them at once would all wait for each other."""
    counts = create_counts_engine(get_settings())
    try:
        assert counts.pool is not engine.pool
        assert counts.pool.size() == 3  # type: ignore[attr-defined]
        assert counts.pool._max_overflow == 0  # type: ignore[attr-defined]
    finally:
        await counts.dispose()


async def test_the_limiter_works_on_postgres(pg: PostgresStore) -> None:
    limiter = RateLimiter(store=pg)
    policy = RatePolicy("pg", "2/hour", shared=True)
    await limiter.hit(policy, "x")
    await limiter.hit(policy, "x")
    with pytest.raises(RateLimitedError) as refused:
        await limiter.hit(policy, "x")
    assert 1 <= refused.value.retry_after <= 3600


async def test_the_clean_up_gets_through_many(pg: PostgresStore, engine: AsyncEngine) -> None:
    """Guessing with many emails leaves some rows for each, faster than one batch is cleaned."""
    async with engine.begin() as conn:
        await conn.execute(
            text("""INSERT INTO rate_limit_counters (key, window_start, count, expires_at)
                SELECT 'old:' || n, 'epoch', 1, now() - interval '1 minute'
                FROM generate_series(1, 25) n""")
        )
    await pg.add("new/one", 3600)
    assert await pg.cleanup(limit=10) == 25
    assert await pg.count("new/one", 3600) == 1
