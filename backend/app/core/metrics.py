"""Event, notification and media counts in the Prometheus format. The request series come
from the gateway, on the same registry."""

from collections.abc import Mapping

from prometheus_client import Counter, Gauge, Histogram

from app.gateway import GatewayMetrics


class Metrics(GatewayMetrics):
    """One registry per app. Labels only take known values, so visitors cannot grow it."""

    def __init__(self) -> None:
        super().__init__()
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

    def event(self, event_type: str, outcome: str) -> None:
        self._events.labels(event_type, outcome).inc()

    def queues(self, depth: Mapping[str, int], oldest_pending_seconds: float) -> None:
        """The state of both queues. Every status must be in `depth`, also with 0."""
        for status, count in depth.items():
            self._queue_depth.labels(status).set(count)
        self._oldest_pending.set(oldest_pending_seconds)
