"""What the measurements of a load test mean. No clock, no Docker, no files but k6's own, so that
every sentence of a report can be tested (backend/tests/unit/test_load_results.py)."""

import csv
import math
import statistics
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

# The targets of docs/superpowers/specs/2026-12-29-observability-design.md.
TARGET_SECONDS = 0.5
TARGET_BROKEN = 0.005
WITH_TARGET = frozenset({"tour_list", "tour_page"})
# k6 starts the requests evenly, so a step has nearly all of them. Fewer: they were not sent.
SENT_AT_LEAST = 0.98
NOISE = 0.10
# "Somebody was faster" or "you have asked already": a right answer to a booking.
FINE_FOR_BOOKINGS = 409


@dataclass(frozen=True)
class Request:
    at: float  # when it was sent, in seconds
    seconds: float
    status: int  # 0: no answer
    kind: str

    @property
    def good(self) -> bool:
        return 200 <= self.status < 300 or (
            self.kind == "book" and self.status == FINE_FOR_BOOKINGS
        )


@dataclass
class Run:
    requests: dict[str, list[Request]] = field(default_factory=dict)  # by k6's scenario
    waited: list[float] = field(default_factory=list)  # seconds of a person, all tries together


@dataclass(frozen=True)
class Step:
    rate: float  # requests a second that were asked for
    sent: int
    on_time: float  # the share of the wanted requests that k6 could send
    good_per_second: float  # those answered within the step
    p50: float | None  # seconds, of the good answers of pages with a target
    p95: float | None  # of the slower kind of page
    refused: float  # shares of all that were sent: 503, which is polite
    broken: float  # another 5xx, or no answer
    unexpected: float  # a 4xx that nobody should have got, such as 429
    meets_targets: bool


def read(path: Path) -> Run:
    requests: dict[str, list[Request]] = defaultdict(list)
    waited = []
    with path.open(newline="") as file:
        for row in csv.DictReader(file):
            match row["metric_name"]:
                case "http_req_duration":
                    seconds = float(row["metric_value"]) / 1000
                    requests[row["scenario"]].append(
                        Request(
                            round(int(row["timestamp"]) / 1000 - seconds, 3),
                            seconds,
                            int(row["status"] or 0),
                            row["name"],
                        )
                    )
                case "waited":
                    waited.append(float(row["metric_value"]) / 1000)
    return Run(dict(requests), waited)


def percentile(values: Iterable[float], percent: float) -> float:
    """The nearest rank: a time that somebody really waited."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("no values")
    return ordered[max(0, math.ceil(len(ordered) * percent / 100) - 1)]


def measure(requests: Sequence[Request], rate: float, seconds: float) -> Step:
    sent = len(requests)
    good = [r for r in requests if r.good]
    refused = sum(r.status == 503 for r in requests)
    broken = sum(r.status == 0 or (r.status >= 500 and r.status != 503) for r in requests)
    pages: dict[str, list[float]] = defaultdict(list)
    for r in good:
        if r.kind in WITH_TARGET:
            pages[r.kind].append(r.seconds)
    times = [t for some in pages.values() for t in some]
    # Each kind by itself. Together, slow tour pages would hide behind the many lists.
    p95 = max((percentile(some, 95) for some in pages.values()), default=None)
    ends = min((r.at for r in requests), default=0.0) + seconds
    in_time = sum(r.at + r.seconds <= ends for r in good)

    def share(count: int) -> float:
        return count / sent if sent else 0.0

    unexpected = sent - len(good) - refused - broken
    return Step(
        rate=rate,
        sent=sent,
        on_time=sent / (rate * seconds),
        good_per_second=in_time / seconds,
        p50=percentile(times, 50) if times else None,
        p95=p95,
        refused=share(refused),
        broken=share(broken),
        unexpected=share(unexpected),
        meets_targets=(
            p95 is not None
            and p95 < TARGET_SECONDS
            # To a visitor a polite refusal is an error too.
            and share(refused + broken) < TARGET_BROKEN
            and share(unexpected) < TARGET_BROKEN
            and sent >= rate * seconds * SENT_AT_LEAST
        ),
    )


def limit_of(steps: Sequence[Step]) -> float:
    """The highest rate that meets the targets, as do all the rates below it."""
    limit = 0.0
    for step in steps:
        if not step.meets_targets:
            break
        limit = step.rate
    return limit


def kept(steps: Sequence[Step]) -> float:
    """How much of its best rate is left at the end, under far more than it can take. A system that
    collapses is busy with work that nobody waits for any more."""
    best = max((s.good_per_second for s in steps), default=0)
    return steps[-1].good_per_second / best if best else 0.0


def recovery(requests: Sequence[Request], end_of_peak: float, until: float) -> float | None:
    """Seconds after the peak from which on every second was within the targets. A second counts for
    the requests that were sent in it. None: it wasn't normal again before the test ended."""
    by_second: dict[int, list[Request]] = defaultdict(list)
    for request in requests:
        by_second[math.floor(request.at - end_of_peak)].append(request)
    last_bad = -1
    for second in range(math.floor(until - end_of_peak)):
        some = by_second[second]
        pages = [r.seconds for r in some if r.good and r.kind in WITH_TARGET]
        # One slow answer of five is no peak: most of them have to be fast.
        fast = not pages or percentile(pages, 50) < TARGET_SECONDS
        if not (some and all(r.good for r in some) and fast):
            last_bad = second
    normal_from = last_bad + 1
    return normal_from if normal_from < math.floor(until - end_of_peak) else None


def growth(samples: Sequence[float]) -> float:
    """From the middle third of a run to its last. The first third fills caches and pools."""
    if len(samples) < 3:
        raise ValueError("too few samples")
    third = len(samples) // 3
    middle = statistics.median(samples[third : 2 * third])
    return statistics.median(samples[-third:]) / middle - 1


def compare(old: float, new: float) -> str:
    """Machines vary. Below a tenth there is nothing to say."""
    if abs(new - old) <= NOISE * old:
        return "no difference"
    return "higher" if new > old else "lower"


def compare_limits(old: Sequence[float], new: Sequence[float]) -> str:
    """The rates are far apart, so one step more can be chance. Every run has to agree."""
    if min(new) > max(old):
        return "higher"
    return "lower" if max(new) < min(old) else "no clear difference"


def median(values: Sequence[float | None]) -> float | None:
    """Of an odd number of runs. None is the worst value: a run in which nobody got an answer."""
    ordered = sorted(math.inf if v is None else v for v in values)
    middle = ordered[len(ordered) // 2]
    return None if math.isinf(middle) else middle
