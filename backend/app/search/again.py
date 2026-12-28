"""A second try for a call that got stuck, while the first one may still answer."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import structlog

from app.search.ports import AIBudgetSpent, AIUnavailable

log = structlog.get_logger()


async def first_answer[T](
    ask: Callable[[], Awaitable[T]],
    ask_again: Callable[[], Awaitable[T]],
    *,
    after: float | None,
    within: float,
) -> T:
    """The answer of `ask`, or of `ask_again`, which starts when nothing has come after so many
    seconds. A refusal before that is not asked again. `within` is for both together, without the
    moment they need to end: the one that isn't needed is cancelled, and both when the caller is."""
    calls = [asyncio.ensure_future(ask())]
    try:
        async with asyncio.timeout(within):
            done, waiting = await asyncio.wait(calls, timeout=after)
            if not done:
                calls.append(asyncio.ensure_future(ask_again()))
                waiting = set(calls)
            while waiting and not any(map(_answered, done)):
                done, waiting = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
    except TimeoutError:
        pass  # an answer that came at the last moment still counts
    finally:
        for call in calls:
            call.cancel()
        # Ends when they have. It also takes their errors, or asyncio would log them.
        results = await asyncio.gather(*calls, return_exceptions=True)
    won = next((i for i, r in enumerate(results) if not isinstance(r, BaseException)), None)
    if len(calls) > 1:
        # The call that is cancelled leaves no other trace, and too many of them are an outage.
        log.info("search_asked_again", won="none" if won is None else ("first", "second")[won])
    for result in results:
        if not isinstance(result, BaseException):
            return result
    # That the allowance is used up matters more than what else went wrong. Otherwise the first
    # call decides: it was made, whatever became of the second.
    if spent := next((r for r in results if isinstance(r, AIBudgetSpent)), None):
        raise spent
    raise results[0] if isinstance(results[0], Exception) else AIUnavailable("too slow")


def _answered(call: asyncio.Future[Any]) -> bool:
    return not call.cancelled() and call.exception() is None
