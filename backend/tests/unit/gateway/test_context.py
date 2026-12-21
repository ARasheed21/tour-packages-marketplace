import re

import pytest

from app.gateway.context import trace_id
from tests.unit.gateway.helpers import bare_app, client


@pytest.mark.parametrize(
    ("sent", "kept"), [("abc-123_.X", True), ("bad id!", False), ("x" * 65, False)]
)
async def test_request_ids_are_echoed_when_valid(sent: str, kept: bool) -> None:
    async with client(bare_app()) as c:
        r = await c.get("/api/v1/things", headers={"X-Request-ID": sent})
    assert (r.headers["X-Request-ID"] == sent) is kept
    assert re.fullmatch(r"[A-Za-z0-9._-]{1,64}", r.headers["X-Request-ID"])


async def test_server_timing_says_how_long_the_app_took() -> None:
    async with client(bare_app()) as c:
        r = await c.get("/api/v1/things")
    assert re.fullmatch(r"app;dur=\d+\.\d", r.headers["Server-Timing"])


def test_a_valid_traceparent_is_followed() -> None:
    trace = "4bf92f3577b34da6a3ce929d0e0e4736"
    scope = {"headers": [(b"traceparent", f"00-{trace}-00f067aa0ba902b7-01".encode())]}
    assert trace_id(scope) == trace
    for bad in (b"nonsense", b"00-" + b"0" * 32 + b"-00f067aa0ba902b7-01"):
        other = trace_id({"headers": [(b"traceparent", bad)]})
        assert re.fullmatch(r"[0-9a-f]{32}", other) and other != "0" * 32


async def test_metrics_count_requests_in_flight_and_by_route() -> None:
    app = bare_app()
    async with client(app) as c:
        await c.get("/api/v1/things")
    text = app.state.gateway.metrics.render().decode()
    assert 'http_requests_total{method="GET",route="/api/v1/things",status="200"} 1.0' in text
    assert "http_in_flight 0.0" in text
