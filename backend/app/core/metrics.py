"""Request counts and timings in the Prometheus format."""

from prometheus_client import (
    CollectorRegistry,
    Counter,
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

    def render(self) -> bytes:
        return generate_latest(self.registry)
