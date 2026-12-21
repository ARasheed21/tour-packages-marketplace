import json

import pytest
from fastapi import FastAPI

from app.gateway import GatewayConfig, middleware_order
from app.gateway.install import ORDER
from tests.unit.gateway.helpers import bare_app, client


def test_a_bare_app_gets_the_whole_pipeline_in_order() -> None:
    app = bare_app(GatewayConfig(allowed_hosts=("test",)))
    assert middleware_order(app) == list(ORDER)


def test_the_marketplace_gets_the_order_with_its_audit_step(app: FastAPI) -> None:
    """Review focus 1: request id outermost; the client's address before the origin lock, the
    block list and the audit context; the body limit before anything reads the body; the load
    shedder before the deadline."""
    order = middleware_order(app)
    expected = [m for m in ORDER if m != "TrustedHostMiddleware"]
    expected.insert(expected.index("RequestShape"), "AuditContextMiddleware")
    assert order == expected


async def test_errors_use_the_envelope_with_the_request_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = bare_app()
    async with client(app) as c:
        r = await c.get("/api/v1/boom")
        assert r.status_code == 500
        assert r.json()["error"]["code"] == "INTERNAL_ERROR"
        assert r.json()["error"]["request_id"] == r.headers["X-Request-ID"]
        assert "secret detail" not in r.text
        missing = await c.get("/api/v2/nothing")
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "NOT_FOUND")
    capsys.readouterr()


async def test_the_access_log_has_the_new_fields(capsys: pytest.CaptureFixture[str]) -> None:
    app = bare_app()
    async with client(app) as c:
        capsys.readouterr()
        await c.post("/api/v1/things", json={"a": 1})
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines() if x[:1] == "{"]
    [line] = [x for x in lines if x["event"] == "request"]
    assert line["route"] == "/api/v1/things"
    assert line["bytes_in"] == len(b'{"a":1}') and line["bytes_out"] > 0
    assert line["edge"] is False and len(line["trace_id"]) == 32
    for name in ("principal_kind", "rate_limited", "shed", "timed_out", "idempotent_replay"):
        assert name in line
    assert "10.0.0.1" not in json.dumps(line)  # never the address
