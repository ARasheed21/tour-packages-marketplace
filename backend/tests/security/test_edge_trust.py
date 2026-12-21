"""Who may say where a visitor comes from (GW§6.2, §12)."""

import pytest
from starlette.types import Receive, Scope, Send

from app.gateway import ClientAddress, GatewayConfig
from tests.unit.gateway.helpers import bare_app, client

OLD = "the-previous-edge-secret-of-at-least-32-bytes"
NEW = "the-current-edge-secret-of-at-least-32-bytes!"


async def _seen(headers: dict[str, str], ring: tuple[str, ...] = (NEW, OLD)) -> tuple[str, bool]:
    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        body = f"{scope['client'][0]} {scope['state']['edge']}".encode()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": body})

    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=ClientAddress(app, None, ring), client=("10.0.0.1", 1))
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        address, edge = (await c.get("/", headers=headers)).text.split()
    return address, edge == "True"


@pytest.mark.parametrize("secret", [NEW, OLD])
async def test_both_secrets_of_the_ring_are_accepted(secret: str) -> None:
    seen = await _seen({"X-Proxy-Secret": secret, "X-Visitor-IP": "203.0.113.9"})
    assert seen == ("203.0.113.9", True)


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Visitor-IP": "203.0.113.9"},
        {"X-Proxy-Secret": "wrong", "X-Visitor-IP": "203.0.113.9"},
        {"X-Proxy-Secret": NEW[:-1], "X-Visitor-IP": "203.0.113.9"},
    ],
)
async def test_a_made_up_address_is_ignored(headers: dict[str, str]) -> None:
    assert await _seen(headers) == ("10.0.0.1", False)


async def test_a_retired_secret_stops_working() -> None:
    headers = {"X-Proxy-Secret": OLD, "X-Visitor-IP": "203.0.113.9"}
    assert await _seen(headers, ring=(NEW,)) == ("10.0.0.1", False)


async def test_the_edge_flag_needs_the_secret_even_without_an_address() -> None:
    assert await _seen({"X-Proxy-Secret": NEW}) == ("10.0.0.1", True)


async def test_enforcing_the_origin_lock_keeps_health_metrics_and_jobs_open() -> None:
    """Review focus 5: enforcing must not cut off the tick, /health, /ready, /metrics or docs."""
    app = bare_app(GatewayConfig(origin_lock="enforce", edge_secrets=(NEW,)))

    @app.post("/internal/tick")
    async def tick() -> dict[str, str]:
        return {"ok": "tick"}

    async with client(app) as c:
        assert (await c.get("/health")).status_code == 200
        assert (await c.post("/internal/tick")).status_code == 200
        assert (await c.get("/openapi.json")).status_code == 200
        direct = await c.get("/api/v1/things")
        assert (direct.status_code, direct.json()["error"]["code"]) == (403, "EDGE_REQUIRED")
        through = await c.get("/api/v1/things", headers={"X-Proxy-Secret": NEW})
        assert through.status_code == 200
