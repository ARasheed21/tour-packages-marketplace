"""The generic background worker (spec D§9.5). Each module adds a step to it.

While nothing is due within IDLE_HORIZON it waits only for the wake-up event and does no
database I/O, so a free host (and its database) can sleep.
"""

import asyncio
import random
from collections.abc import Awaitable, Callable, Collection, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.background import background_run
from app.core.clock import utc_now
from app.gateway.tracing import failed

log = structlog.get_logger()

Sessions = async_sessionmaker[AsyncSession]

IDLE_HORIZON = timedelta(minutes=15)
ERROR_PAUSE = 30.0  # seconds
MAX_ERRORS_IN_A_ROW = 5
DRAIN_BUDGET = 60.0  # seconds of work before run_forever looks at the clock again

_FIRST_DELAY = 60.0  # seconds
_MAX_DELAY = 6 * 3600.0


def backoff_delay(attempt: int, rng: Callable[[], float] = random.random) -> timedelta:
    """How long to wait after failed attempt number ``attempt`` (1-based), ± 20 % jitter."""
    base = min(_FIRST_DELAY * 4.0 ** min(attempt - 1, 10), _MAX_DELAY)  # no float overflow
    return timedelta(seconds=base * (0.8 + 0.4 * rng()))


@dataclass
class StepResult:
    done: int  # units of work handled in this run
    next_due: datetime | None  # when the step next has work, if it knows


class Step(Protocol):
    name: str

    async def run(self, sessions: Sessions) -> StepResult: ...


class Worker:
    def __init__(
        self,
        sessions: Sessions,
        steps: Sequence[Step],
        *,
        clock: Callable[[], datetime] = utc_now,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        after_drain: Callable[[Sessions], Awaitable[None]] | None = None,
        on_failing: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.sessions = sessions  # public: tests point it at their own connection
        self.steps = list(steps)
        self.after_drain = after_drain  # such as updating gauges; may fail
        self._on_failing = on_failing  # told when run_forever gives up until something new
        self._clock = clock
        self._sleep = sleep

    async def run_once(self) -> dict[str, int]:
        """Every step once."""
        return {name: result.done for name, result in (await self._pass()).items()}

    async def drain(
        self, budget_seconds: float, *, without: Collection[str] = ()
    ) -> dict[str, int]:
        """run_once until a pass did nothing or the budget is spent. `without` names steps that
        are left to the background worker."""
        totals, _, _ = await self._drain(budget_seconds, without)
        return totals

    async def run_forever(self, wakeup: asyncio.Event) -> None:
        errors = 0
        while True:
            # Cleared before the work, so a commit during it wakes the next round.
            wakeup.clear()
            broken = False
            with background_run("worker") as current:
                try:
                    _, next_due, finished = await self._drain(DRAIN_BUDGET)
                except Exception as exc:  # such as a database that is still waking up
                    broken = True
                    errors += 1
                    failed(current, type(exc).__name__)
                    log.error("worker_failed", errors_in_a_row=errors, exc_info=exc)
            if broken:
                if errors < MAX_ERRORS_IN_A_ROW:
                    await self._sleep(ERROR_PAUSE)
                else:
                    errors = 0
                    if self._on_failing is not None:
                        await self._on_failing()
                    await wakeup.wait()
                continue
            errors = 0
            if finished:
                await self._idle(wakeup, next_due)

    async def _pass(self, without: Collection[str] = ()) -> dict[str, StepResult]:
        steps = [step for step in self.steps if step.name not in without]
        return {step.name: await step.run(self.sessions) for step in steps}

    async def _drain(
        self, budget_seconds: float, without: Collection[str] = ()
    ) -> tuple[dict[str, int], datetime | None, bool]:
        result = await self._work(budget_seconds, without)
        if self.after_drain is not None:
            try:
                await self.after_drain(self.sessions)
            except Exception as exc:
                log.warning("after_drain_failed", exc_info=exc)
        return result

    async def _work(
        self, budget_seconds: float, without: Collection[str]
    ) -> tuple[dict[str, int], datetime | None, bool]:
        """Totals, the earliest next_due of the last pass, and whether the work ran out."""
        deadline = self._clock() + timedelta(seconds=budget_seconds)
        totals = {step.name: 0 for step in self.steps}
        while True:
            results = await self._pass(without)
            for name, result in results.items():
                totals[name] += result.done
            dues = [r.next_due for r in results.values() if r.next_due is not None]
            next_due = min(dues, default=None)
            if not any(r.done for r in results.values()):
                return totals, next_due, True
            if self._clock() >= deadline:
                return totals, next_due, False

    async def _idle(self, wakeup: asyncio.Event, next_due: datetime | None) -> None:
        """Sleep until next_due or until woken; with nothing due soon, only until woken."""
        now = self._clock()
        if next_due is None or next_due - now > IDLE_HORIZON:
            await wakeup.wait()
            return
        # Due now but nothing was done: another worker holds the rows. Do not spin.
        seconds = max((next_due - now).total_seconds(), 1.0)
        sleeping = asyncio.ensure_future(self._sleep(seconds))
        woken = asyncio.ensure_future(wakeup.wait())
        try:
            await asyncio.wait((sleeping, woken), return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (sleeping, woken):
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
