"""The scheduled tick: named jobs run in order within a time budget (spec D§11)."""

import time
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Literal

import structlog

from app.core.alerts import Problem
from app.gateway.tracing import span

log = structlog.get_logger()

FAILED = -1
SKIPS_A_DAY = 2  # a busy run may skip a job; the next one does it


@dataclass
class ItemFailures:
    count: int = 0


_failures: ContextVar[ItemFailures | None] = ContextVar("item_failures", default=None)


@contextmanager
def count_item_failures() -> Iterator[ItemFailures]:
    """How often `item_failed` is called inside."""
    found = ItemFailures()
    token = _failures.set(found)
    try:
        yield found
    finally:
        _failures.reset(token)


def item_failed() -> None:
    """Call it where work on many things goes on after one of them failed, next to its log line.
    Otherwise a run in which all of them fail looks like one with nothing to do."""
    found = _failures.get()
    if found is not None:
        found.count += 1


@dataclass(frozen=True)
class Job:
    name: str
    # Gets the seconds left; returns how much it did, or a count per part (e.g. the worker's
    # steps), which the answer lists under the part's own name.
    run: Callable[[float], Awaitable[int | dict[str, int]]]


@dataclass
class JobsRun:
    done: dict[str, int] = field(default_factory=dict)  # -1: the whole job failed
    failed_items: dict[str, int] = field(default_factory=dict)  # by job, only where there are any
    skipped: list[str] = field(default_factory=list)  # no time was left for them
    seconds: dict[str, float] = field(default_factory=dict)  # by job, of those that ran
    crashed: list[str] = field(default_factory=list)  # the jobs that failed as a whole

    @property
    def outcome(self) -> Literal["ok", "partial", "failed"]:
        """`failed`: most jobs crashed, which is what a database that is down looks like. The
        others had nothing to do and never asked it."""
        if 2 * len(self.crashed) > len(self.seconds):
            return "failed"
        return "partial" if self.crashed or self.failed_items or self.skipped else "ok"

    def job_outcomes(self) -> dict[str, str]:
        found = dict.fromkeys(self.seconds, "ok")
        found |= dict.fromkeys(self.failed_items, "items_failed")
        found |= dict.fromkeys(self.crashed, "failed")
        return found | dict.fromkeys(self.skipped, "skipped")

    def problems(self) -> list[Problem]:
        return [
            *(
                Problem(name, f"The job {name} failed.")
                for name, count in self.done.items()
                if count == FAILED
            ),
            *(
                Problem(
                    f"{name}:items",
                    f"The job {name} could not handle {count} "
                    f"{'item' if count == 1 else 'items'}. It tries again in the next run.",
                )
                for name, count in self.failed_items.items()
            ),
            *(
                Problem(
                    f"{name}:skipped",
                    f"The job {name} was skipped {SKIPS_A_DAY + 1} times today, because the jobs "
                    "before it used up the time.",
                    after=SKIPS_A_DAY + 1,
                )
                for name in self.skipped
            ),
        ]


async def run_jobs(
    jobs: Sequence[Job],
    budget_seconds: float = 25.0,
    clock: Callable[[], float] = time.monotonic,
) -> JobsRun:
    """Each job once, in order, while budget is left. A job that fails is logged and counts
    -1; the ones after it still run."""
    deadline = clock() + budget_seconds
    run = JobsRun()
    for job in jobs:
        left = deadline - clock()
        if left <= 0:
            log.warning("job_skipped", job=job.name, reason="no time left")
            run.skipped.append(job.name)
            continue
        started = clock()
        try:
            with span(f"job {job.name}"), count_item_failures() as failures:
                result = await job.run(left)
        except Exception as exc:
            log.error("job_failed", job=job.name, exc_info=exc)
            run.done[job.name] = FAILED
            run.crashed.append(job.name)
            continue
        finally:
            run.seconds[job.name] = clock() - started
        if failures.count:
            run.failed_items[job.name] = failures.count
        if isinstance(result, dict):
            run.done.update(result)
        else:
            run.done[job.name] = result
    return run
