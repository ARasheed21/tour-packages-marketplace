import asyncio
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models_registry import SEARCH_TABLES
from app.search.budget import Budget, estimated_neurons
from app.search.retention import clean_up
from app.search.types import Model

NOW = datetime(2027, 1, 10, 23, 59, tzinfo=UTC)
Sessions = async_sessionmaker[AsyncSession]


def budget(sessions: Sessions, clock: Callable[[], datetime] = lambda: NOW) -> Budget:
    return Budget(sessions, SEARCH_TABLES, search_limit=9_000, day_limit=10_000, clock=clock)


async def usage(sessions: Sessions, day: date = date(2027, 1, 10)) -> Any:
    table = SEARCH_TABLES.usage
    async with sessions() as s:
        return (await s.execute(select(table).where(table.c.day == day))).one_or_none()


async def test_many_at_once_cannot_go_over_the_limit(sessions: Sessions) -> None:
    ours = budget(sessions)
    slots = asyncio.Semaphore(12)  # connections

    async def one() -> bool:
        async with slots:
            return await ours.take(200)

    allowed = await asyncio.gather(*(one() for _ in range(50)))
    assert sum(allowed) == 45
    assert (await usage(sessions)).neurons == 9_000


async def test_indexing_goes_on_after_the_searches_have_stopped(sessions: Sessions) -> None:
    ours = budget(sessions)
    assert await ours.take(9_000)
    assert not await ours.take(1)
    assert await ours.take(1_000, indexing=True)
    assert not await ours.take(0.001, indexing=True)


async def test_one_call_that_is_too_large_uses_nothing(sessions: Sessions) -> None:
    assert not await budget(sessions).take(9_001)
    assert await usage(sessions) is None


async def test_a_new_utc_day_starts_at_zero(sessions: Sessions) -> None:
    now = NOW
    ours = budget(sessions, lambda: now)
    assert await ours.take(9_000)
    now = NOW + timedelta(minutes=1)
    assert await ours.take(100)
    assert (await usage(sessions, date(2027, 1, 11))).neurons == 100


async def test_tiny_calls_count_too(sessions: Sessions) -> None:
    ours = budget(sessions)
    for _ in range(3):
        assert await ours.take(0.001)
    assert (await usage(sessions)).neurons == Decimal("0.03")


async def test_the_provider_has_the_last_word(sessions: Sessions) -> None:
    ours = budget(sessions)
    for _ in range(2):
        assert await ours.spent(NOW) == datetime(2027, 1, 11, 0, 1, tzinfo=UTC)
        assert not await ours.take(1, indexing=True)
        assert (await usage(sessions)).neurons == 10_000


async def test_used_up_around_midnight_does_not_spend_the_new_day(sessions: Sessions) -> None:
    after = datetime(2027, 1, 11, 0, 0, 3, tzinfo=UTC)
    ours = budget(sessions, lambda: after)
    await ours.spent(NOW)  # asked before midnight, answered after it
    assert await ours.take(1)
    # Our clock may be ahead of the provider's: it still counts the old day.
    assert await ours.spent(after) == after + timedelta(minutes=10)
    assert await ours.take(1)


async def test_counts_are_added_up(sessions: Sessions) -> None:
    ours = budget(sessions)
    await ours.count(searches=1)
    await ours.count(searches=1, without_ai=1, found_nothing=1)
    row = await usage(sessions)
    assert (row.searches, row.without_ai, row.found_nothing, row.neurons) == (2, 1, 1, 0)


def test_the_estimate_is_rather_too_high() -> None:
    model = Model("m", neurons_in=1_000_000, neurons_out=2_000_000)
    assert estimated_neurons(model, ["a" * 300]) == 120
    assert estimated_neurons(model, ["a" * 300, "b"], tokens_out=5) == 120 + 21 + 10
    assert estimated_neurons(model, ["ص" * 300]) == 220


async def test_old_answers_and_days_are_deleted(sessions: Sessions) -> None:
    async with sessions() as s:
        for days, key in ((31, "a"), (29, "b")):
            await s.execute(insert(SEARCH_TABLES.answers).values(
                key=key * 64, sentence="camp", created_at=NOW - timedelta(days=days)))  # fmt: skip
        for days in (401, 399):
            await s.execute(
                insert(SEARCH_TABLES.usage).values(day=NOW.date() - timedelta(days=days))
            )
        await s.commit()
    assert await clean_up(sessions, SEARCH_TABLES, NOW) == 2
    async with sessions() as s:
        assert (await s.scalars(select(SEARCH_TABLES.answers.c.key))).all() == ["b" * 64]
    assert await clean_up(sessions, SEARCH_TABLES, NOW) == 0
