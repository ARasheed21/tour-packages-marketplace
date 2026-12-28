"""A second try for a call that got stuck, while the first one may still answer."""

import asyncio
from collections.abc import Awaitable, Callable

from app.search.ports import AIBudgetSpent, AIUnavailable


async def first_answer[T](
    ask: Callable[[], Awaitable[T]],
    ask_again: Callable[[], Awaitable[T]],
    *,
    after: float | None,
    within: float,
) -> T:
    """The answer of `ask`, or of `ask_again`, which starts when nothing has come after so many
    seconds. A refusal before that is not asked again. The one that isn't needed is cancelled, and
    so are both when the caller is."""
    calls = [asyncio.ensure_future(ask())]
    try:
        async with asyncio.timeout(within):
            done, waiting = await asyncio.wait(calls, timeout=after)
            if not done:
                calls.append(asyncio.ensure_future(ask_again()))
                waiting = set(calls)
            while waiting and not any(call.exception() is None for call in done):
                done, waiting = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
    except TimeoutError:
        raise AIUnavailable("too slow") from None
    finally:
        for call in calls:
            call.cancel()
        # Ends when they have. It also takes their errors, or asyncio would log them.
        results = await asyncio.gather(*calls, return_exceptions=True)
    errors = []
    for result in results:
        if not isinstance(result, BaseException):
            return result
        errors.append(result)
    # That the allowance is used up matters more than what else went wrong.
    raise next((e for e in errors if isinstance(e, AIBudgetSpent)), errors[0])
