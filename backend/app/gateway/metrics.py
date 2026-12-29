"""The gateway's Prometheus series. The app adds its own to the same registry."""

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

KNOWN_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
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
# Up to where a request is stopped (15 s, and a little for the answer). 0.5 is the target for pages.
_REQUEST_SECONDS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 15, 20)
_OUTBOUND_SECONDS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 20, 30)
# Asked by machines, all the time or on a schedule. They would hide what visitors get.
_MACHINES = ("/health", "/ready", "/metrics", "/internal/")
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
            buckets=_REQUEST_SECONDS,
            registry=self.registry,
        )
        self._targets = Counter(
            "api_requests",
            "Visitors' requests by result, for the reliability target: ok or server_error.",
            ("result",),
            registry=self.registry,
        )
        for result in ("ok", "server_error"):
            self._targets.labels(result)  # from the start: increase() misses a series' first 1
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
        self._outbound_seconds = Histogram(
            "outbound_request_duration_seconds",
            "Time of one call to an outside service, by service.",
            ("service",),
            buckets=_OUTBOUND_SECONDS,
            registry=self.registry,
        )
        self._circuit = Gauge(
            "circuit_state",
            "Breaker per outside service: 0 closed, 1 half open, 2 open.",
            ("service",),
            registry=self.registry,
        )

    def observe(self, method: str, route: str | None, status: int, seconds: float) -> None:
        # A method the address doesn't have (405) is an address we don't have. Otherwise a visitor
        # could make a set of series for each pair of the two.
        named = route if route is not None and status != 405 else "unmatched"
        known = (method if method in KNOWN_METHODS else "other", named)
        self._requests.labels(*known, str(status)).inc()
        self._seconds.labels(*known).observe(seconds)
        failed = status >= 500
        # Without a route it is an address we don't have, unless we failed before we looked.
        visitor = failed if route is None else not route.startswith(_MACHINES)
        if visitor:
            self._targets.labels("server_error" if failed else "ok").inc()

    def in_flight(self, change: int) -> None:
        self._in_flight.inc(change)

    def rejected(self, reason: str) -> None:
        self._rejections.labels(reason if reason in REJECTIONS else "other").inc()

    def replayed(self) -> None:
        self._replays.inc()

    def outbound(self, service: str, outcome: str, seconds: float | None = None) -> None:
        """`seconds` is None when nobody was called, because the breaker is open."""
        self._outbound.labels(service, outcome if outcome in _OUTCOMES else "error").inc()
        if seconds is not None:
            self._outbound_seconds.labels(service).observe(seconds)

    def circuit(self, service: str, state: str) -> None:
        self._circuit.labels(service).set(_CIRCUIT[state])

    def render(self) -> bytes:
        return generate_latest(self.registry)
