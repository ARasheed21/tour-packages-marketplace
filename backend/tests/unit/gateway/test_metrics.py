"""What the gateway measures for the reliability targets and alerts."""

import httpx
import pytest

from app.gateway import CircuitBreaker, GatewayMetrics, ResilientClient, UpstreamUnavailable
from tests.unit.gateway.helpers import bare_app, client


def value(metrics: GatewayMetrics, name: str, **labels: str) -> float | None:
    return metrics.registry.get_sample_value(name, labels)


def test_time_groups_go_past_the_request_limit() -> None:
    metrics = GatewayMetrics()
    metrics.observe("GET", "/api/v1/things", 504, 16.0)
    route = {"method": "GET", "route": "/api/v1/things"}
    name = "http_request_duration_seconds_bucket"
    assert value(metrics, name, le="15.0", **route) == 0
    assert value(metrics, name, le="20.0", **route) == 1
    assert value(metrics, name, le="0.5", **route) == 0  # the target for pages


def test_both_results_exist_before_the_first_request() -> None:
    """A counter that first appears with 1 looks unchanged to `increase()`."""
    metrics = GatewayMetrics()
    assert value(metrics, "api_requests_total", result="ok") == 0
    assert value(metrics, "api_requests_total", result="server_error") == 0


@pytest.mark.parametrize(
    ("route", "status", "ok", "server_error"),
    [
        ("/api/v1/things", 200, 1, 0),
        ("/api/v1/things", 404, 1, 0),
        ("/api/v1/things", 500, 0, 1),
        ("/api/v1/things", 503, 0, 1),
        (None, 404, 0, 0),  # a robot looking for something we don't have
        (None, 503, 0, 1),  # turned away by load shedding, before the route is known
        ("/health", 200, 0, 0),
        ("/ready", 503, 0, 0),
        ("/metrics", 200, 0, 0),
        ("/internal/tick", 200, 0, 0),
    ],
)
def test_only_what_visitors_ask_counts_towards_the_target(
    route: str | None, status: int, ok: int, server_error: int
) -> None:
    metrics = GatewayMetrics()
    metrics.observe("GET", route, status, 0.1)
    assert value(metrics, "api_requests_total", result="ok") == ok
    assert value(metrics, "api_requests_total", result="server_error") == server_error


async def test_an_unexpected_error_counts_against_the_target() -> None:
    app = bare_app()
    async with client(app) as c:
        await c.get("/api/v1/boom")
    metrics = app.state.gateway.metrics
    assert value(metrics, "api_requests_total", result="server_error") == 1


async def test_outside_calls_are_timed_by_service() -> None:
    metrics = GatewayMetrics()
    calls = ResilientClient(
        "maps",
        metrics=metrics,
        breaker=CircuitBreaker(failures=1),
        transport=httpx.MockTransport(lambda _: httpx.Response(500)),
    )
    await calls.post("https://maps.example/x")
    with pytest.raises(UpstreamUnavailable):
        await calls.post("https://maps.example/x")  # the breaker is open: nobody was called
    assert value(metrics, "outbound_request_duration_seconds_count", service="maps") == 1
    assert value(metrics, "outbound_requests_total", service="maps", outcome="open") == 1
