import asyncio
import time
from typing import Any

import pytest
import structlog

from app.integrations.search import SEARCH_CONFIG
from app.search import again
from app.search.again import first_answer
from app.search.ports import AIBudgetSpent, AINotAsked, AIUnavailable


@pytest.fixture(autouse=True)
def logs(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    capture = structlog.testing.LogCapture()
    logger = structlog.wrap_logger(structlog.PrintLogger(), processors=[capture])
    monkeypatch.setattr(again, "log", logger)
    return capture.entries


async def stuck() -> str:
    await asyncio.Event().wait()
    raise AssertionError("unreachable")


def says(answer: str | Exception) -> Any:
    async def call() -> str:
        if isinstance(answer, Exception):
            raise answer
        return answer

    return call


def test_it_is_on_for_visitors() -> None:
    assert SEARCH_CONFIG.embed_again_after is not None
    assert 0 < SEARCH_CONFIG.embed_again_after < SEARCH_CONFIG.embed_within


async def test_a_second_call_is_noted_with_who_answered(logs: list[Any]) -> None:
    assert await first_answer(says("1"), says("2"), after=5, within=9) == "1"
    assert logs == []
    assert await first_answer(stuck, says("2"), after=0.01, within=9) == "2"
    with pytest.raises(AIUnavailable, match="too slow"):
        await first_answer(stuck, stuck, after=0.01, within=0.05)
    assert [(e["event"], e["won"]) for e in logs] == [
        ("search_asked_again", "second"), ("search_asked_again", "none")
    ]  # fmt: skip


async def test_an_answer_that_is_there_at_the_deadline_counts() -> None:
    answered = asyncio.Event()

    async def late() -> str:
        await answered.wait()
        return "1"

    async def busy() -> str:
        # Nothing else runs until the deadline is over, and then both happen at once.
        answered.set()
        await asyncio.sleep(0)
        time.sleep(0.2)  # noqa: ASYNC251
        return await stuck()

    assert await first_answer(late, busy, after=0.01, within=0.1) == "1"


@pytest.mark.parametrize("first", [stuck, says(AIUnavailable("HTTP 500"))])
async def test_a_used_up_allowance_is_always_passed_on(first: Any) -> None:
    async def slowly() -> str:
        await asyncio.sleep(0.03)
        result: str = await first()
        return result

    with pytest.raises(AIBudgetSpent):
        await first_answer(slowly, says(AIBudgetSpent("used up")), after=0.01, within=0.1)


async def test_a_first_call_that_was_made_is_not_called_unmade() -> None:
    """Or its budget would be given back."""
    with pytest.raises(AIUnavailable) as caught:
        await first_answer(stuck, says(AINotAsked("open")), after=0.01, within=0.05)
    assert type(caught.value) is AIUnavailable


async def test_leaving_ends_both_calls() -> None:
    ended = 0

    async def slow_to_end() -> str:
        nonlocal ended
        try:
            return await stuck()
        finally:
            await asyncio.sleep(0.01)
            ended += 1

    task = asyncio.create_task(first_answer(slow_to_end, slow_to_end, after=0.01, within=9))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ended == 2
