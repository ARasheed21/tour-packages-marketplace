"""The scheduled tick: named jobs run in order within a time budget (spec D§11)."""

import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

import structlog

log = structlog.get_logger()

FAILED = -1


@dataclass(frozen=True)
class Job:
    name: str
    # Gets the seconds left; returns how much it did, or a count per part (e.g. the worker's
    # steps), which the answer lists under the part's own name.
    run: Callable[[float], Awaitable[int | dict[str, int]]]


async def run_jobs(
    jobs: Sequence[Job],
    budget_seconds: float = 25.0,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, int]:
    """Each job once, in order, while budget is left. A job that fails is logged and counts
    -1; the ones after it still run."""
    deadline = clock() + budget_seconds
    done: dict[str, int] = {}
    for job in jobs:
        left = deadline - clock()
        if left <= 0:
            log.warning("job_skipped", job=job.name, reason="no time left")
            continue
        try:
            result = await job.run(left)
        except Exception as exc:
            log.error("job_failed", job=job.name, exc_info=exc)
            done[job.name] = FAILED
            continue
        if isinstance(result, dict):
            done.update(result)
        else:
            done[job.name] = result
    return done
