"""The bot check (GW§8.8), against a pretend Turnstile."""

import asyncio
from typing import Any

import httpx
import pytest
from fastapi import Request

from app.gateway import (
    CircuitBreaker,
    GatewayPorts,
    ResilientClient,
    RetryPolicy,
    Turnstile,
    human_check,
    human_check_after_failures,
    note_failure,
)
from app.gateway.human import RecentFailures
from app.gateway.ratelimit import RateLimiter
from tests.unit.gateway.helpers import bare_app, client


class Fake:
    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.forms: list[dict[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.forms.append(dict(httpx.QueryParams(request.content.decode())))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)


def turnstile(fake: Fake) -> Turnstile:
    return Turnstile(
        "the-secret",
        ResilientClient(
            "turnstile",
            retry=RetryPolicy(attempts=1, base=0),
            breaker=CircuitBreaker(),
            transport=httpx.MockTransport(fake),
        ),
    )


async def test_a_good_token_passes_with_the_address() -> None:
    fake = Fake({"success": True})
    assert await turnstile(fake).verify("token", "203.0.113.7")
    [form] = fake.forms
    assert (form["secret"], form["response"], form["remoteip"]) == (
        "the-secret",
        "token",
        "203.0.113.7",
    )


@pytest.mark.parametrize("code", ["invalid-input-response", "timeout-or-duplicate"])
async def test_a_bad_or_used_token_is_refused(code: str) -> None:
    assert not await turnstile(Fake({"success": False, "error-codes": [code]})).verify("t", None)


async def test_an_endless_token_is_refused_without_asking() -> None:
    fake = Fake({"success": True})
    assert not await turnstile(fake).verify("x" * 2049, None)
    assert fake.forms == []


@pytest.mark.parametrize(
    "answer",
    [
        httpx.ConnectError("down"),
        httpx.Response(503),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json=["what"]),
        {"success": False, "error-codes": ["internal-error"]},
        {"success": False, "error-codes": ["invalid-input-secret"]},  # our mistake, not theirs
    ],
)
async def test_an_outage_lets_people_through(answer: Any) -> None:
    assert await turnstile(Fake(answer)).verify("token", None)


async def test_a_lost_answer_is_asked_again_with_the_same_key() -> None:
    fake = Fake(httpx.ConnectError("lost"), {"success": True})
    assert await turnstile(fake).verify("token", None)
    first, second = fake.forms
    assert first["idempotency_key"] == second["idempotency_key"]


async def test_forms_need_a_token_only_while_the_check_is_on() -> None:
    fake = Fake({"success": True})
    for human, headers, status in (
        (None, {}, 200),
        (turnstile(fake), {}, 403),
        (turnstile(fake), {"X-Human-Check": "token"}, 200),
    ):
        app = bare_app(ports=GatewayPorts(human=human))

        @app.post("/api/v1/form", dependencies=[human_check()])
        async def form() -> dict[str, str]:
            return {"ok": "yes"}

        async with client(app) as c:
            r = await c.post("/api/v1/form", headers=headers)
        assert r.status_code == status
        if status == 403:
            assert r.json()["error"]["code"] == "HUMAN_CHECK_FAILED"


async def test_only_an_address_with_several_failures_needs_it() -> None:
    app = bare_app(ports=GatewayPorts(human=turnstile(Fake({"success": True}))))

    @app.post("/api/v1/login", dependencies=[human_check_after_failures()])
    async def login(request: Request) -> None:
        await note_failure(request)

    async with client(app) as c, client(app, "10.0.0.2") as other:
        seen = [(await c.post("/api/v1/login")).status_code for _ in range(4)]
        assert seen == [200, 200, 200, 403]
        assert (
            await c.post("/api/v1/login", headers={"X-Human-Check": "token"})
        ).status_code == 200
        assert (await other.post("/api/v1/login")).status_code == 200


async def test_failures_add_up_over_copies_and_are_forgotten() -> None:
    together = RateLimiter()
    one, two = (RecentFailures(together, threshold=2, window=1) for _ in range(2))
    await one.add("a")
    assert not await two.suspicious("a")
    await two.add("a")
    assert await one.suspicious("a") and await two.suspicious("a")
    assert not await one.suspicious("b")
    await asyncio.sleep(1.1)
    assert not await one.suspicious("a")
