"""Reports from browsers. Anybody can send one, so it must stay harmless."""

import json
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.gateway import RateLimiter
from tests.tracing import Spans

URL = "/api/v1/website-errors"
REPORT = {
    "kind": "page",
    "name": "TypeError",
    "page": "/tours/:tourId/:slug?",
    "version": "abc123456789",
    "place": "/assets/TourPage-B1x_9.js:10:2417",
    "request_id": "req_1",
}


async def test_a_report_is_logged_and_counted(
    client: AsyncClient, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    answer = await client.post(URL, json=REPORT)
    assert answer.status_code == 204
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    [line] = [x for x in lines if x["event"] == "website_error"]
    assert line["level"] == "error"
    assert line["caused_by"] == "req_1"
    assert line["request_id"] == answer.headers["X-Request-ID"]
    for field in ("kind", "name", "page", "version", "place"):
        assert line[field] == REPORT[field]
    assert 'website_errors_total{kind="page"} 1.0' in (await client.get("/metrics")).text


async def test_a_report_never_asks_the_database(client: AsyncClient, spans: Spans) -> None:
    await client.post(URL, json=REPORT)  # the gateway reads its block list once a minute
    before = len(spans.names())
    await client.post(URL, json=REPORT)
    assert spans.names()[before:] == [f"POST {URL}"]


@pytest.mark.parametrize(
    "more",
    [
        {"place": None, "request_id": None},
        {"page": "/", "version": "dev"},
        {"page": "/admin/users/:userId"},
        {"page": "/*"},
    ],
)
async def test_other_true_reports(client: AsyncClient, more: dict[str, Any]) -> None:
    assert (await client.post(URL, json={**REPORT, **more})).status_code == 204


@pytest.mark.parametrize(
    "more",
    [
        {"kind": "other"},
        {"name": "mona@example.com"},
        {"name": "Type Error"},
        {"page": "/tours/0190a5b2-7c3e-7def"},
        {"page": "/search?q=mona"},
        {"page": "https://example.com/"},
        {"version": "1.0\n"},
        {"place": "https://evil.example.com/x.js:1:1"},
        {"place": "/assets/../x.js:1:1"},
        {"request_id": "a b"},
        {"request_id": "x" * 65},
        {"message": "Mona wrote this"},
    ],
)
async def test_text_that_could_be_personal_is_refused(
    client: AsyncClient, more: dict[str, Any]
) -> None:
    assert (await client.post(URL, json={**REPORT, **more})).status_code == 422


async def test_a_large_body_is_refused(client: AsyncClient) -> None:
    answer = await client.post(URL, json={**REPORT, "name": "X" * 3000})
    assert answer.status_code == 413


async def test_a_flood_from_one_address_is_stopped(app: FastAPI, client: AsyncClient) -> None:
    app.state.rate_limiter = RateLimiter()
    answers = [(await client.post(URL, json=REPORT)).status_code for _ in range(12)]
    assert answers == [204] * 10 + [429] * 2
