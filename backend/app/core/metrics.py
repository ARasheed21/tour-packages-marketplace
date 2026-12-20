"""Request, event and notification counts in the Prometheus format."""

from collections.abc import Mapping

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})


class Metrics:
    """One registry per app. Labels only take known values, so visitors cannot grow it."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        labels = ("method", "route", "status")
        self._requests = Counter(
            "http_requests", "HTTP requests answered.", labels, registry=self.registry
        )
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
            "outbox_oldest_pending_seconds",
            "Age of the oldest event still waiting, when the worker last finished.",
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
        self._seconds = Histogram(
            "http_request_duration_seconds",
            "Time to answer a request.",
            labels[:2],
            registry=self.registry,
        )

    def observe(self, method: str, route: str | None, status: int, seconds: float) -> None:
        known = (method if method in _METHODS else "other", route or "unmatched")
        self._requests.labels(*known, str(status)).inc()
        self._seconds.labels(*known).observe(seconds)

    def delivery(self, channel: str, provider: str, outcome: str) -> None:
        self._deliveries.labels(channel, provider, outcome).inc()

    def media(self, result: str, seconds: float) -> None:
        self._media.labels(result).inc()
        self._media_seconds.observe(seconds)

    def event(self, event_type: str, outcome: str) -> None:
        self._events.labels(event_type, outcome).inc()

    def queues(self, depth: Mapping[str, int], oldest_pending_seconds: float) -> None:
        """The state of both queues. Every status must be in `depth`, also with 0."""
        for status, count in depth.items():
            self._queue_depth.labels(status).set(count)
        self._oldest_pending.set(oldest_pending_seconds)

    def render(self) -> bytes:
        return generate_latest(self.registry)
