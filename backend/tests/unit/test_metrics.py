from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import create_async_engine

from app.core.jobs import Job, JobsRun, item_failed, run_jobs
from app.core.metrics import Metrics

T0 = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
EMPTY = {"pending": 0, "sending": 0, "failed": 0, "dead": 0}
OLDEST = "outbox_oldest_pending_timestamp_seconds"


def value(metrics: Metrics, name: str, **labels: str) -> float | None:
    return metrics.registry.get_sample_value(name, labels)


# --- the oldest waiting event ------------------------------------------------------------


def test_the_oldest_event_is_the_time_it_was_created() -> None:
    metrics = Metrics()
    assert value(metrics, OLDEST) == 0
    metrics.queues(EMPTY, T0, asked_at=T0 + timedelta(minutes=5))
    assert value(metrics, OLDEST) == T0.timestamp()
    metrics.queues(EMPTY, None, asked_at=T0 + timedelta(minutes=6))
    assert value(metrics, OLDEST) == 0


def test_a_new_event_shows_even_if_the_worker_never_runs_again() -> None:
    metrics = Metrics()
    metrics.event_waiting(T0)
    metrics.event_waiting(T0 + timedelta(minutes=9))  # not the oldest
    assert value(metrics, OLDEST) == T0.timestamp()


def test_an_event_saved_while_the_worker_looked_is_not_forgotten() -> None:
    metrics = Metrics()
    metrics.event_waiting(T0 + timedelta(seconds=2))
    metrics.queues(EMPTY, None, asked_at=T0)  # its look at the database is older
    assert value(metrics, OLDEST) == (T0 + timedelta(seconds=2)).timestamp()
    metrics.queues(EMPTY, None, asked_at=T0 + timedelta(seconds=3))
    assert value(metrics, OLDEST) == 0


def test_an_event_that_arrives_behind_a_waiting_one_is_not_forgotten_either() -> None:
    metrics = Metrics()
    metrics.queues(EMPTY, T0, asked_at=T0 + timedelta(minutes=1))
    late = T0 + timedelta(minutes=3)
    metrics.event_waiting(late)
    metrics.queues(EMPTY, None, asked_at=T0 + timedelta(minutes=2))
    assert value(metrics, OLDEST) == late.timestamp()


# --- jobs --------------------------------------------------------------------------------


async def _run(*jobs: Job, clock: list[float] | None = None) -> JobsRun:
    now = clock or [0.0]
    return await run_jobs(jobs, 25, clock=lambda: now[0])


async def _ok(_: float) -> dict[str, int]:
    return {}  # nothing to do is a success too


async def _boom(_: float) -> int:
    raise RuntimeError("database asleep")


async def test_each_job_has_a_result_and_a_duration() -> None:
    now = [0.0]

    async def items(_: float) -> int:
        item_failed()
        now[0] += 3
        return 1

    async def long(_: float) -> int:
        now[0] += 30
        return 1

    run = await _run(
        Job("quiet", _ok),
        Job("items", items),
        Job("boom", _boom),
        Job("long", long),
        Job("late", _ok),
        clock=now,
    )
    metrics = Metrics()
    metrics.jobs(run, T0)
    for job, outcome in (
        ("quiet", "ok"),
        ("items", "items_failed"),
        ("boom", "failed"),
        ("long", "ok"),
        ("late", "skipped"),
    ):
        assert value(metrics, "job_results_total", task=job, outcome=outcome) == 1, job
    assert value(metrics, "job_last_duration_seconds", task="items") == 3
    assert value(metrics, "job_last_duration_seconds", task="late") is None


async def test_a_run_counts_as_success_while_something_worked() -> None:
    metrics = Metrics()
    for outcome in ("ok", "partial", "failed"):
        assert value(metrics, "tick_runs_total", outcome=outcome) == 0
    metrics.jobs(await _run(Job("a", _ok)), T0)
    assert value(metrics, "tick_runs_total", outcome="ok") == 1
    assert value(metrics, "tick_last_success_timestamp_seconds") == T0.timestamp()
    metrics.jobs(await _run(Job("a", _ok), Job("b", _boom)), T0 + timedelta(hours=1))
    assert value(metrics, "tick_runs_total", outcome="partial") == 1
    later = (T0 + timedelta(hours=1)).timestamp()
    assert value(metrics, "tick_last_success_timestamp_seconds") == later


async def test_a_run_in_which_everything_failed_is_no_success() -> None:
    """That is what a database that is down looks like."""
    metrics = Metrics()
    metrics.jobs(await _run(Job("a", _boom), Job("b", _boom)), T0)
    assert value(metrics, "tick_runs_total", outcome="failed") == 1
    assert value(metrics, "tick_last_success_timestamp_seconds") == 0


# --- the rest ----------------------------------------------------------------------------


async def test_database_connections_are_read_when_somebody_looks() -> None:
    metrics = Metrics()
    engine = create_async_engine("postgresql+asyncpg://nobody@localhost/none", pool_size=5)
    counts = create_async_engine(engine.url, pool_size=3, max_overflow=0)
    metrics.watch_pools(engine, counts)
    assert value(metrics, "db_connections", state="in_use") == 0
    assert value(metrics, "db_connections", state="idle") == 0
    assert value(metrics, "db_connections", state="max") == 18  # 5, 10 more when it is busy, and 3


def test_the_version_that_runs_is_named() -> None:
    assert value(Metrics(version="abc123"), "app_info", version="abc123") == 1
    assert value(Metrics(), "app_info", version="unknown") == 1


def test_website_errors_exist_before_the_first() -> None:
    metrics = Metrics()
    for kind in ("page", "script", "promise"):
        assert value(metrics, "website_errors_total", kind=kind) == 0
