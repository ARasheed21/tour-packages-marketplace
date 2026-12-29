"""Spans: what they are called, how they are connected, and what they must never hold."""

import asyncio
import re
from typing import Any

import httpx
import pytest
from opentelemetry.trace import SpanKind, StatusCode

from app.gateway import GatewayConfig, ResilientClient
from app.gateway.tracing import current_traceparent, link_to, span
from tests.tracing import Spans
from tests.unit.gateway.helpers import bare_app, client

PRIVATE = "mona@example.com"


async def test_a_request_is_named_by_its_route(spans: Spans) -> None:
    async with client(bare_app()) as c:
        r = await c.get(f"/api/v1/things?email={PRIVATE}")
    found = spans.one("GET /api/v1/things")
    assert found.kind is SpanKind.SERVER
    assert found.attributes is not None
    assert found.attributes["request_id"] == r.headers["X-Request-ID"]
    assert found.attributes["http.route"] == "/api/v1/things"
    assert found.attributes["http.response.status_code"] == 200
    assert found.status.status_code is StatusCode.UNSET
    assert PRIVATE not in spans.text()


async def test_an_unknown_address_is_not_repeated(spans: Spans) -> None:
    async with client(bare_app()) as c:
        await c.get(f"/api/v1/{PRIVATE}")
    assert spans.names() == ["GET unmatched"]
    assert PRIVATE not in spans.text()


async def test_an_error_leaves_its_type_and_never_its_message(spans: Spans) -> None:
    async with client(bare_app()) as c:
        await c.get("/api/v1/boom")
    found = spans.one("GET /api/v1/boom")
    assert found.status.status_code is StatusCode.ERROR
    assert found.attributes is not None and found.attributes["error.type"] == "RuntimeError"
    assert "secret detail" not in spans.text()


async def test_a_request_that_took_too_long_is_an_error(spans: Spans) -> None:
    async with client(bare_app(GatewayConfig(request_budget_seconds=0.05))) as c:
        assert (await c.get("/api/v1/slow")).status_code == 504
    assert spans.one("GET /api/v1/slow").status.status_code is StatusCode.ERROR


async def test_health_checks_are_not_traced(spans: Spans) -> None:
    async with client(bare_app()) as c:
        await c.get("/health")
    assert spans.names() == []


async def test_a_visitor_cannot_write_into_our_traces(spans: Spans) -> None:
    trace = "4bf92f3577b34da6a3ce929d0e0e4736"
    async with client(bare_app()) as c:
        # "00" at the end would also ask us not to record it.
        header = {"traceparent": f"00-{trace}-00f067aa0ba902b7-00"}
        await c.get("/api/v1/things", headers=header)
    found = spans.one("GET /api/v1/things")
    assert found.parent is None
    assert format(found.context.trace_id, "032x") != trace


async def test_the_log_names_the_trace(spans: Spans, capsys: pytest.CaptureFixture[str]) -> None:
    async with client(bare_app()) as c:
        await c.get("/api/v1/things")
    trace_id = format(spans.one("GET /api/v1/things").context.trace_id, "032x")
    assert trace_id in capsys.readouterr().out


async def test_requests_at_the_same_time_do_not_mix(spans: Spans) -> None:
    async with client(bare_app()) as c:
        await asyncio.gather(*(c.get("/api/v1/slow?seconds=0.02") for _ in range(5)))
    assert len({s.context.trace_id for s in spans.all()}) == 5
    assert all(s.parent is None for s in spans.all())


def _calls(answer: Any) -> ResilientClient:
    return ResilientClient("maps", transport=httpx.MockTransport(answer))


async def test_an_outside_call_is_part_of_the_trace(spans: Spans) -> None:
    calls = _calls(lambda _: httpx.Response(503))
    with span("work"):
        await calls.post(f"https://maps.example/{PRIVATE}?key=secret", json={"to": PRIVATE})
    call, work = spans.one("POST maps"), spans.one("work")
    assert call.kind is SpanKind.CLIENT
    assert call.parent is not None and call.parent.span_id == work.context.span_id
    assert call.attributes is not None
    assert call.attributes["http.response.status_code"] == 503
    assert call.status.status_code is StatusCode.ERROR
    assert PRIVATE not in spans.text() and "maps.example" not in spans.text()


async def test_an_outside_call_that_fails_leaves_only_its_type(spans: Spans) -> None:
    def broken(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(f"could not reach {PRIVATE}")

    with pytest.raises(httpx.ConnectTimeout):
        await _calls(broken).post("https://maps.example/")
    found = spans.one("POST maps")
    assert found.attributes is not None and found.attributes["error.type"] == "ConnectTimeout"
    assert PRIVATE not in spans.text()


def test_a_link_leads_back_to_where_something_began(spans: Spans) -> None:
    assert current_traceparent() is None
    with span("request"):
        sent = current_traceparent()
    assert sent is not None and re.fullmatch(r"00-[0-9a-f]{32}-[0-9a-f]{16}-0[13]", sent)
    with span("later", links=link_to(sent)):
        pass
    [link] = spans.one("later").links
    assert link.context.span_id == spans.one("request").context.span_id


@pytest.mark.parametrize("sent", [None, "", "nonsense", f"00-{'0' * 32}-{'0' * 16}-01", 5])
def test_a_wrong_link_is_left_out(sent: Any) -> None:
    assert link_to(sent) == []
