"""Event, notification and media counts in the Prometheus format. The request series come
from the gateway, on the same registry."""

from collections.abc import Callable, Mapping
from datetime import datetime

from prometheus_client import (
    Counter,
    Gauge,
    Histogram,
    ProcessCollector,
    disable_created_metrics,
)
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import QueuePool

from app.core.jobs import JobsRun
from app.gateway import GatewayMetrics

WEBSITE_ERROR_KINDS = ("page", "script", "promise")
# 300 is the target: 99% of events within 5 minutes.
_EVENT_AGES = (1, 5, 15, 60, 300, 900, 3600, 21600)

# A second series for each counter, which nobody reads.
disable_created_metrics()  # type: ignore[no-untyped-call]


class Metrics(GatewayMetrics):
    """One registry per app. Labels only take known values, so visitors cannot grow it."""

    def __init__(self, version: str | None = None) -> None:
        super().__init__()
        ProcessCollector(registry=self.registry)  # memory and CPU, on Linux
        Gauge("app_info", "The version that runs.", ("version",), registry=self.registry).labels(
            version or "unknown"
        ).set(1)
        self._deliveries = Counter(
            "notifications_deliveries",
            "Tries to deliver a notification, by channel, provider and outcome.",
            ("channel", "provider", "outcome"),
            registry=self.registry,
        )
        self._events = Counter(
            "outbox_events",
            "Events handed to their subscribers, by type and outcome.",
            ("type", "outcome"),
            registry=self.registry,
        )
        self._queue_depth = Gauge(
            "notifications_queue_depth",
            "Emails that are not sent, by status, when the worker last finished.",
            ("status",),
            registry=self.registry,
        )
        self._oldest_pending = Gauge(
            "outbox_oldest_pending_timestamp_seconds",
            "When the oldest event still waiting was created, or 0. A time and not an age: an age "
            "would stand still when the worker is stuck.",
            registry=self.registry,
        )
        self._oldest: datetime | None = None
        self._new_events: tuple[datetime, datetime] | None = None  # the first and the last
        self._event_age = Histogram(
            "outbox_event_age_seconds",
            "Time from the creation of an event until it was handled or given up.",
            buckets=_EVENT_AGES,
            registry=self.registry,
        )
        # "task", because Prometheus itself calls where it reads from "job".
        self._jobs = Counter(
            "job_results",
            "Scheduled jobs, by job and outcome: ok, items_failed, failed or skipped.",
            ("task", "outcome"),
            registry=self.registry,
        )
        self._job_seconds = Gauge(
            "job_last_duration_seconds",
            "How long a scheduled job took the last time.",
            ("task",),
            registry=self.registry,
        )
        self._ticks = Counter(
            "tick_runs",
            "Runs of the scheduled jobs: ok, partial, or failed (most crashed or none started).",
            ("outcome",),
            registry=self.registry,
        )
        self._website_errors = Counter(
            "website_errors",
            "Errors that browsers reported, by kind: page, script or promise.",
            ("kind",),
            registry=self.registry,
        )
        # From the start: increase() misses the first 1 of a series that wasn't there.
        for outcome in ("ok", "partial", "failed"):
            self._ticks.labels(outcome)
        for kind in WEBSITE_ERROR_KINDS:
            self._website_errors.labels(kind)
        self._last_tick = Gauge(
            "tick_last_success_timestamp_seconds",
            "When the scheduled jobs last ran and something worked. 0: not since the start.",
            registry=self.registry,
        )
        self._connections = Gauge(
            "db_connections",
            "Database connections of this process: in_use, idle, and the most there can be.",
            ("state",),
            registry=self.registry,
        )
        self._analytics = Counter(
            "analytics_events",
            "Analytics events, by source (web, server) and outcome: stored, duplicate, failed, "
            "or why it was dropped.",
            ("source", "outcome"),
            registry=self.registry,
        )
        self._media = Counter(
            "media_processed",
            "Uploads the worker handled, by result: ready, failed, retry or stale.",
            ("result",),
            registry=self.registry,
        )
        self._media_seconds = Histogram(
            "media_processing_seconds",
            "Time to check one upload and store its versions.",
            registry=self.registry,
        )

        self._payments = Counter(
            "payment_results",
            "What the payment company said, by source (start, callback, check, job, refund) and "
            "outcome.",
            ("source", "outcome"),
            registry=self.registry,
        )

    def payment(self, source: str, outcome: str) -> None:
        self._payments.labels(source, outcome).inc()

    def delivery(self, channel: str, provider: str, outcome: str) -> None:
        self._deliveries.labels(channel, provider, outcome).inc()

    def media(self, result: str, seconds: float) -> None:
        self._media.labels(result).inc()
        self._media_seconds.observe(seconds)

    def analytics(self, source: str, outcome: str, count: int = 1) -> None:
        self._analytics.labels(source, outcome).inc(count)

    def event(self, event_type: str, outcome: str, age_seconds: float) -> None:
        self._events.labels(event_type, outcome).inc()
        if outcome != "failed":  # that one is tried again
            self._event_age.observe(max(age_seconds, 0.0))

    def event_waiting(self, at: datetime) -> None:
        """An event was just saved. Known without the worker, which may be stuck."""
        if self._new_events is None:
            self._new_events = (at, at)
            if self._oldest is None:
                self._show_oldest(at)
        else:
            self._new_events = (self._new_events[0], at)

    def queues(self, depth: Mapping[str, int], oldest: datetime | None, asked_at: datetime) -> None:
        """The state of both queues, as the database said after `asked_at`. Every status must be
        in `depth`, also with 0. `oldest`: when the oldest waiting event was created."""
        for status, count in depth.items():
            self._queue_depth.labels(status).set(count)
        # Events saved since then are not in that answer.
        if self._new_events is not None:
            first, last = self._new_events
            first = first if first >= asked_at else last
            self._new_events = (first, last) if last >= asked_at else None
            if oldest is None and self._new_events is not None:
                oldest = first
        self._show_oldest(oldest)

    def _show_oldest(self, at: datetime | None) -> None:
        self._oldest = at
        self._oldest_pending.set(at.timestamp() if at is not None else 0)

    def jobs(self, run: JobsRun, now: datetime) -> None:
        """One run of the scheduled jobs."""
        for job, outcome in run.job_outcomes().items():
            self._jobs.labels(job, outcome).inc()
        for job, seconds in run.seconds.items():
            self._job_seconds.labels(job).set(seconds)
        self._ticks.labels(run.outcome).inc()
        if run.outcome != "failed":
            self._last_tick.set(now.timestamp())

    def jobs_not_started(self) -> None:
        self._ticks.labels("failed").inc()

    def website_error(self, kind: str) -> None:
        self._website_errors.labels(kind).inc()

    def watch_pools(self, *engines: AsyncEngine) -> None:
        """Read from the engines whenever somebody asks for the measurements. Costs no query."""

        def total(number: Callable[[QueuePool], int]) -> Callable[[], float]:
            def read() -> float:
                pools = [engine.pool for engine in engines]  # not kept: dispose() makes new ones
                return sum(number(pool) for pool in pools if isinstance(pool, QueuePool))

            return read

        self._connections.labels("in_use").set_function(total(lambda pool: pool.checkedout()))
        self._connections.labels("idle").set_function(total(lambda pool: pool.checkedin()))
        self._connections.labels("max").set_function(
            total(lambda pool: pool.size() + max(pool._max_overflow, 0))
        )
