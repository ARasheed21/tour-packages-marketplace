import contextlib
import time
from collections.abc import Sequence

import pytest
from starlette.requests import Request

from app.gateway import (
    DefaultLimits,
    GatewayConfig,
    GatewayPorts,
    Key,
    MemoryStore,
    RateLimitedError,
    RateLimiter,
    RatePolicy,
    rate_limit,
)
from app.gateway.ratelimit import Algorithm, Count, Window
from tests.unit.gateway.helpers import bare_app, client


async def test_a_policy_can_hold_burst_and_sustained_limits() -> None:
    limiter = RateLimiter()
    policy = RatePolicy("burst", "2/second;3/minute")
    await limiter.hit(policy, "a")
    await limiter.hit(policy, "a")
    with pytest.raises(RateLimitedError) as refused:
        await limiter.hit(policy, "a")
    assert refused.value.retry_after >= 1 and refused.value.policy is policy
    await limiter.hit(policy, "b")  # another key has its own count


@pytest.mark.parametrize("algorithm", ["fixed", "moving"])
async def test_both_algorithms_count_exactly(algorithm: Algorithm) -> None:
    limiter = RateLimiter()
    policy = RatePolicy("x", "3/minute", algorithm=algorithm)
    for _ in range(3):
        await limiter.hit(policy, "k")
    with pytest.raises(RateLimitedError):
        await limiter.hit(policy, "k")


async def test_disabled_limits_count_nothing() -> None:
    limiter = RateLimiter(enabled=False)
    for _ in range(10):
        await limiter.hit(RatePolicy("x", "1/minute"), "k")


class BrokenStore:
    async def hit_all(self, counts: Sequence[Count]) -> list[Window]:
        raise ConnectionError("store down")

    async def add(self, key: str, seconds: int) -> int:
        raise ConnectionError("store down")

    async def count(self, key: str, seconds: int) -> int:
        raise ConnectionError("store down")


async def test_a_broken_store_leaves_each_copy_its_own_count() -> None:
    limiter = RateLimiter(store=BrokenStore())
    policy = RatePolicy("x", "2/minute", shared=True)
    await limiter.hit(policy, "k")
    await limiter.hit(policy, "k")
    with pytest.raises(RateLimitedError):
        await limiter.hit(policy, "k")
    assert [await limiter.add("failed/k", 60) for _ in range(2)] == [1, 2]
    assert await limiter.count("failed/k", 60) == 2


async def test_only_shared_policies_go_to_the_store() -> None:
    """The others stop floods, and must not cost a trip to the database for each page."""
    store = MemoryStore()
    one, two = RateLimiter(store=store), RateLimiter(store=store)
    for policy, together in ((RatePolicy("s", "1/minute", shared=True), True),
                             (RatePolicy("own", "1/minute"), False)):  # fmt: skip
        await one.hit(policy, "k")
        assert await two.allows(policy, "k") is not together


async def test_after_a_refusal_the_next_limits_are_not_counted() -> None:
    """Or one address could use up the limit of somebody else's email, and lock them out."""
    limiter = RateLimiter()
    mine, theirs = RatePolicy("ip", "1/minute"), RatePolicy("email", "2/minute", shared=True)
    for _ in range(5):
        with contextlib.suppress(RateLimitedError):
            await limiter.hit_all((mine, ("1.2.3.4",)), (theirs, ("mona",)))
    assert await limiter.allows(theirs, "mona")


def _request(body: bytes = b"", address: str = "10.0.0.1") -> Request:
    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": body, "more_body": False}

    scope = {"type": "http", "headers": [], "client": (address, 1), "method": "POST"}
    return Request(scope, receive)  # type: ignore[arg-type]


async def test_keys() -> None:
    assert await Key.ip.parts(_request(), None) == ("10.0.0.1",)
    assert await Key.principal.parts(_request(), "u1") == ("p:u1",)
    assert await Key.principal.parts(_request(), None) == ("10.0.0.1",)
    assert await Key.global_.parts(_request(), None) == ()
    body = b'{"email": " Mona@Example.com "}'
    assert await Key.field("email").parts(_request(body), None) == ("mona@example.com",)
    assert await Key.ip_and("email").parts(_request(body), None) == (
        "10.0.0.1",
        "mona@example.com",
    )
    assert await Key.field("email").parts(_request(b"not json"), None) is None
    assert await Key.ip.parts(_request(address="2001:db8:1:2::9"), None) == ("2001:db8:1:2::/64",)


async def test_routes_get_ratelimit_headers_and_429() -> None:
    app = bare_app()
    policy = RatePolicy("things", "2/minute")

    @app.post("/api/v1/limited", dependencies=[rate_limit(policy)])
    async def limited() -> dict[str, str]:
        return {"ok": "yes"}

    async with client(app) as c:
        first = await c.post("/api/v1/limited")
        assert first.headers["RateLimit-Policy"] == '"things";q=2;w=60'
        assert first.headers["RateLimit"].startswith('"things";r=1;t=')
        await c.post("/api/v1/limited")
        refused = await c.post("/api/v1/limited")
    assert (refused.status_code, refused.json()["error"]["code"]) == (429, "RATE_LIMITED")
    assert int(refused.headers["Retry-After"]) > 0


async def test_default_limits_per_address_and_per_principal() -> None:
    from fastapi import Depends

    from app.gateway import default_limits

    config = GatewayConfig(default_limits=DefaultLimits("3/minute", "5/minute", "2/minute"))
    app = bare_app(config, GatewayPorts(principal_key=lambda r: r.headers.get("x-user")))

    @app.get("/api/v1/d", dependencies=[Depends(default_limits)])
    async def read() -> dict[str, str]:
        return {"ok": "read"}

    @app.post("/api/v1/d", dependencies=[Depends(default_limits)])
    async def write() -> dict[str, str]:
        return {"ok": "write"}

    async with client(app) as c:
        anonymous = [(await c.get("/api/v1/d")).status_code for _ in range(4)]
        signed_in = [
            (await c.get("/api/v1/d", headers={"x-user": "u"})).status_code for _ in range(6)
        ]
        writes = [
            (await c.post("/api/v1/d", headers={"x-user": "w"})).status_code for _ in range(3)
        ]
    assert anonymous == [200, 200, 200, 429]
    assert signed_in == [200] * 5 + [429]
    assert writes == [200, 200, 429]


async def test_memory_store_windows() -> None:
    from limits import parse

    store = MemoryStore()
    item = parse("2/minute")
    [first] = await store.hit_all([Count(item, "k", "fixed")])
    [second] = await store.hit_all([Count(item, "k", "fixed")])
    [third] = await store.hit_all([Count(item, "k", "fixed")])
    assert (first.allowed, first.remaining) == (True, 1)
    assert (second.allowed, second.remaining) == (True, 0)
    assert third.allowed is False and third.reset_at > time.time()


async def test_what_a_request_can_go_on_without_is_counted_and_refuses_nobody() -> None:
    limiter = RateLimiter()
    policy = RatePolicy("extra", "2/minute")
    assert [await limiter.allows(policy, "a") for _ in range(3)] == [True, True, False]
    assert await limiter.allows(policy, "b")
    assert await RateLimiter(enabled=False).allows(policy, "a")
