"""The gateway's Prometheus series. The app adds its own to the same registry."""

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
# Every reason the gateway turns a request away. Labels only take known values.
REJECTIONS = frozenset(
    {
        "rate_limited",
        "shed",
        "timeout",
        "blocked",
        "too_large",
        "origin",
        "origin_report",
        "unsupported_type",
        "bad_shape",
        "idempotency",
        "limiter_error",
        "block_list_error",
        "human_check",
        "human_check_error",
    }
)
_OUTCOMES = frozenset({"ok", "error", "timeout", "refused", "open"})
_CIRCUIT = {"closed": 0, "half_open": 1, "open": 2}


class GatewayMetrics:
    """One registry per app, so tests and two apps in one process never share counts."""

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = registry or CollectorRegistry()
        labels = ("method", "route", "status")
        self._requests = Counter(
            "http_requests", "HTTP requests answered.", labels, registry=self.registry
        )
        self._seconds = Histogram(
            "http_request_duration_seconds",
            "Time to answer a request.",
            labels[:2],
            registry=self.registry,
        )
        self._in_flight = Gauge(
            "http_in_flight", "Requests being answered now.", registry=self.registry
        )
        self._rejections = Counter(
            "gateway_rejections",
            "Requests the gateway turned away (or would have, in report mode), by reason.",
            ("reason",),
            registry=self.registry,
        )
        self._replays = Counter(
            "idempotency_replays",
            "Answers replayed for a repeated Idempotency-Key.",
            registry=self.registry,
        )
        self._outbound = Counter(
            "outbound_requests",
            "Calls to outside services, by service and outcome.",
            ("service", "outcome"),
            registry=self.registry,
        )
        self._circuit = Gauge(
            "circuit_state",
            "Breaker per outside service: 0 closed, 1 half open, 2 open.",
            ("service",),
            registry=self.registry,
        )

    def observe(self, method: str, route: str | None, status: int, seconds: float) -> None:
        known = (method if method in _METHODS else "other", route or "unmatched")
        self._requests.labels(*known, str(status)).inc()
        self._seconds.labels(*known).observe(seconds)

    def in_flight(self, change: int) -> None:
        self._in_flight.inc(change)

    def rejected(self, reason: str) -> None:
        self._rejections.labels(reason if reason in REJECTIONS else "other").inc()

    def replayed(self) -> None:
        self._replays.inc()

    def outbound(self, service: str, outcome: str) -> None:
        self._outbound.labels(service, outcome if outcome in _OUTCOMES else "error").inc()

    def circuit(self, service: str, state: str) -> None:
        self._circuit.labels(service).set(_CIRCUIT[state])

    def render(self) -> bytes:
        return generate_latest(self.registry)
