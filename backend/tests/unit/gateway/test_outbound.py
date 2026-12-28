import asyncio

import httpx
import pytest

from app.gateway import CircuitBreaker, ResilientClient, RetryPolicy, UpstreamUnavailable
from app.gateway.outbound import UpstreamTimeout
from app.gateway.state import deadline_ctx


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_breaker_opens_waits_and_tries_once() -> None:
    clock = Clock()
    breaker = CircuitBreaker(failures=3, window=30, open_for=30, clock=clock)
    for _ in range(3):
        assert breaker.allow()
        breaker.failure()
    assert breaker.state == "open" and not breaker.allow()
    clock.now += 31
    assert breaker.state == "half_open"
    assert breaker.allow() and not breaker.allow()  # one trial at a time
    breaker.failure()
    assert breaker.state == "open"
    clock.now += 31
    assert breaker.allow()
    breaker.success()
    assert breaker.state == "closed" and breaker.allow()


def test_old_failures_fall_out_of_the_window() -> None:
    clock = Clock()
    breaker = CircuitBreaker(failures=3, window=30, clock=clock)
    breaker.failure()
    breaker.failure()
    clock.now += 31
    breaker.failure()
    assert breaker.state == "closed"


def test_a_disabled_breaker_never_opens() -> None:
    breaker = CircuitBreaker.disabled()
    for _ in range(100):
        breaker.failure()
    assert breaker.allow() and breaker.state == "closed"


def _client(
    responses: list[int | Exception], **kwargs: object
) -> tuple[ResilientClient, list[str]]:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        answer = responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, headers={"Retry-After": "0"} if answer == 503 else {})

    retry = RetryPolicy(attempts=2, base=0.001, cap=0.01)
    transport = httpx.MockTransport(handler)
    return ResilientClient("svc", transport=transport, retry=retry, **kwargs), calls  # type: ignore[arg-type]


async def test_safe_calls_are_retried_and_unsafe_ones_never() -> None:
    client, calls = _client([503, 503, 200])
    assert (await client.get("http://svc/x")).status_code == 200
    assert calls == ["GET"] * 3
    client, calls = _client([503, 200])
    assert (await client.post("http://svc/x")).status_code == 503
    assert calls == ["POST"]


async def test_network_errors_are_retried_only_when_safe() -> None:
    error = httpx.ConnectError("down")
    client, calls = _client([error, 200])
    assert (await client.get("http://svc/x")).status_code == 200
    client, calls = _client([error, 200])
    with pytest.raises(httpx.ConnectError):
        await client.post("http://svc/x")
    assert calls == ["POST"]


async def test_an_open_breaker_fails_fast() -> None:
    client, calls = _client([500] * 5, breaker=CircuitBreaker(failures=2))
    await client.post("http://svc/x")
    await client.post("http://svc/x")
    with pytest.raises(UpstreamUnavailable) as refused:
        await client.post("http://svc/x")
    assert refused.value.code == "UPSTREAM_UNAVAILABLE" and len(calls) == 2


async def test_no_retry_past_the_callers_deadline() -> None:
    client, calls = _client([503, 200])
    token = deadline_ctx.set(asyncio.get_running_loop().time() + 0.5)
    try:
        assert (await client.get("http://svc/x")).status_code == 503
    finally:
        deadline_ctx.reset(token)
    assert calls == ["GET"]


async def _half_open(**kwargs: object) -> tuple[ResilientClient, CircuitBreaker]:
    clock = Clock()
    breaker = CircuitBreaker(failures=1, open_for=30, clock=clock)
    client, _ = _client([500, 200], breaker=breaker, **kwargs)
    await client.post("http://svc/x")
    clock.now += 31
    assert breaker.state == "half_open"
    return client, breaker


async def test_a_trial_without_time_left_does_not_keep_the_circuit_open() -> None:
    client, breaker = await _half_open()
    token = deadline_ctx.set(asyncio.get_running_loop().time() - 1)
    try:
        with pytest.raises(UpstreamTimeout):
            await client.post("http://svc/x")
    finally:
        deadline_ctx.reset(token)
    assert (await client.post("http://svc/x")).status_code == 200
    assert breaker.state == "closed"


async def test_a_cancelled_trial_does_not_keep_the_circuit_open() -> None:
    client, breaker = await _half_open()
    working = client.transport

    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(60)
        raise AssertionError("unreachable")

    client.transport = httpx.MockTransport(hang)
    trial = asyncio.create_task(client.post("http://svc/x"))
    await asyncio.sleep(0.05)
    with pytest.raises(UpstreamUnavailable):  # still one trial at a time
        await client.post("http://svc/x")
    trial.cancel()
    with pytest.raises(asyncio.CancelledError):
        await trial
    client.transport = working
    assert (await client.post("http://svc/x")).status_code == 200
    assert breaker.state == "closed"


async def test_a_try_that_takes_too_long_as_a_whole_is_a_failure_of_the_service() -> None:
    async def hangs(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(10)
        raise AssertionError

    http = ResilientClient(
        "x", total=0.02, transport=httpx.MockTransport(hangs), breaker=CircuitBreaker(failures=2)
    )
    for _ in range(2):
        with pytest.raises(TimeoutError):
            await http.post("https://x.test")
    with pytest.raises(UpstreamUnavailable):
        await http.post("https://x.test")
