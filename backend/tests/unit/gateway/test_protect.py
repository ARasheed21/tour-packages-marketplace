import asyncio
import json
import time
from collections.abc import AsyncIterator, Sequence
from datetime import datetime

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from app.gateway import GatewayConfig, GatewayPorts, budget
from app.gateway.metrics import GatewayMetrics
from app.gateway.protect import AutoBlocker, BlockList, OriginLock
from app.gateway.ratelimit import RateLimiter
from tests.unit.gateway.helpers import bare_app, client

# --- origin lock ------------------------------------------------------------------------


async def test_report_mode_serves_and_counts_direct_calls(
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = bare_app(GatewayConfig(origin_lock="report"))
    async with client(app) as c:
        capsys.readouterr()
        assert (await c.get("/api/v1/things")).status_code == 200
        assert (await c.get("/health")).status_code == 200
    events = [json.loads(x)["event"] for x in capsys.readouterr().out.splitlines() if x[:1] == "{"]
    assert events.count("origin_direct_call") == 1
    metrics = app.state.gateway.metrics.render().decode()
    assert 'gateway_rejections_total{reason="origin_report"} 1.0' in metrics


# --- block list -------------------------------------------------------------------------


class Blocks:
    def __init__(self, networks: Sequence[str] = (), fail: bool = False) -> None:
        self.list = list(networks)
        self.fail = fail
        self.reads = 0
        self.added: list[tuple[str, str]] = []

    async def networks(self) -> Sequence[str]:
        self.reads += 1
        if self.fail:
            raise ConnectionError("database down")
        return self.list

    async def add_temporary(self, network: str, reason: str, until: datetime) -> None:
        self.added.append((network, reason))
        self.list.append(network)


@pytest.mark.parametrize(
    ("address", "blocked"),
    [
        ("203.0.113.7", True),
        ("203.0.113.200", True),
        ("203.0.114.1", False),
        ("2001:db8:1::5", True),
        ("2001:db8:2::5", False),
        ("::ffff:203.0.113.8", True),
    ],
)
async def test_blocked_networks_get_403(address: str, blocked: bool) -> None:
    source = Blocks(["203.0.113.0/24", "2001:db8:1::/48"])
    app = bare_app(ports=GatewayPorts(block_source=source))
    async with client(app, address) as c:
        r = await c.get("/api/v1/things")
        assert (r.status_code == 403) is blocked
        if blocked:
            assert r.json()["error"]["code"] == "BLOCKED"
            assert (await c.get("/health")).status_code == 200  # never blocked


async def test_the_list_is_read_once_a_minute_and_fails_open() -> None:
    source = Blocks(["203.0.113.0/24"])
    app = bare_app(ports=GatewayPorts(block_source=source))
    async with client(app, "203.0.113.1") as c:
        for _ in range(3):
            assert (await c.get("/api/v1/things")).status_code == 403
        assert source.reads == 1
        source.fail = True
        app.state.gateway.blocks.invalidate()
        assert (await c.get("/api/v1/things")).status_code == 403  # the last list stays
    async with client(bare_app(ports=GatewayPorts(block_source=Blocks(fail=True)))) as c:
        assert (await c.get("/api/v1/things")).status_code == 200


class SlowBlocks(Blocks):
    """Answers only when it is told to."""

    def __init__(self, networks: Sequence[str] = ()) -> None:
        super().__init__(networks)
        self.answers = asyncio.Event()

    async def networks(self) -> Sequence[str]:
        found = list(await super().networks())
        await self.answers.wait()
        return found


async def test_a_database_that_hangs_holds_nobody_up_for_long() -> None:
    """It is read before a request's own time limit begins, so nothing else would end the wait."""
    source = SlowBlocks(["203.0.113.0/24"])
    blocks = BlockList(source, GatewayMetrics(), cache_seconds=0.5, patience=0.2)
    source.answers.set()
    assert await blocks.blocked("203.0.113.1")
    source.answers.clear()
    await asyncio.sleep(0.6)  # time to read it again

    started = time.monotonic()
    async with asyncio.timeout(1):
        found = await asyncio.gather(*(blocks.blocked("203.0.113.1") for _ in range(20)))
    assert all(found), "the last list stays meanwhile"
    assert time.monotonic() - started < 0.35
    started = time.monotonic()
    assert await blocks.blocked("203.0.113.1")
    assert time.monotonic() - started < 0.1, "only the first ones wait"
    assert source.reads == 2, "one asks for all"


async def test_a_block_that_is_added_during_a_slow_read_counts() -> None:
    source = SlowBlocks()
    blocks = BlockList(source, GatewayMetrics(), patience=0.05)
    assert not await blocks.blocked("203.0.113.1")
    source.list.append("203.0.113.1")
    blocks.invalidate()  # the read that is on its way doesn't know the new one
    source.answers.set()
    assert await blocks.blocked("203.0.113.1")
    await asyncio.sleep(0.01)
    assert await blocks.blocked("203.0.113.1")


async def test_repeated_refusals_of_auth_limits_block_the_address() -> None:
    from app.gateway import RatePolicy, rate_limit

    source = Blocks()
    app = bare_app(
        GatewayConfig(auto_block_threshold=3, auto_block_seconds=60),
        GatewayPorts(block_source=source),
    )
    login = RatePolicy("login", "1/minute", auto_block=True)

    @app.post("/api/v1/login", dependencies=[rate_limit(login)])
    async def sign_in() -> dict[str, str]:
        return {"ok": "in"}

    async with client(app, "198.51.100.4") as c:
        codes = [(await c.post("/api/v1/login")).status_code for _ in range(4)]
        assert codes == [200, 429, 429, 429]
        assert source.added == [("198.51.100.4", "auto")]
        assert (await c.get("/api/v1/things")).status_code == 403


# --- headers ----------------------------------------------------------------------------


async def test_api_answers_carry_the_security_headers() -> None:
    async with client(bare_app(GatewayConfig(hosted=True))) as c:
        api = await c.get("/api/v1/things")
        docs = await c.get("/docs")
        health = await c.get("/health")
    assert api.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert api.headers["Cross-Origin-Resource-Policy"] == "same-site"
    assert api.headers["Cache-Control"] == "no-store"
    assert api.headers["X-Content-Type-Options"] == "nosniff"
    assert "max-age" in api.headers["Strict-Transport-Security"]
    assert "Content-Security-Policy" not in docs.headers  # Swagger loads its scripts
    assert "Cache-Control" not in health.headers


# --- request shape ----------------------------------------------------------------------


async def test_api_bodies_must_be_json() -> None:
    async with client(bare_app()) as c:
        form = await c.post("/api/v1/things", data={"a": "1"})
        assert (form.status_code, form.json()["error"]["code"]) == (415, "UNSUPPORTED_MEDIA_TYPE")
        assert (await c.post("/api/v1/things", json={"a": 1})).status_code == 200
        typed = {"Content-Type": "application/merge-patch+json"}
        assert (await c.post("/api/v1/things", content=b"{}", headers=typed)).status_code == 200


async def test_raw_upload_paths_take_other_types() -> None:
    app = bare_app(raw_paths=[r"^/api/v1/files$"])

    @app.put("/api/v1/files")
    async def upload() -> dict[str, str]:
        return {"ok": "file"}

    async with client(app) as c:
        r = await c.put(
            "/api/v1/files", content=b"\xff\xd8", headers={"Content-Type": "image/jpeg"}
        )
    assert r.status_code == 200


@pytest.mark.parametrize(
    ("kwargs", "status", "code"),
    [
        ({"params": {f"p{i}": "1" for i in range(51)}}, 414, "URI_TOO_LONG"),
        ({"params": {"q": "x" * 33_000}}, 414, "URI_TOO_LONG"),
        ({"headers": {"X-Big": "x" * 17_000}}, 431, "HEADERS_TOO_LARGE"),
    ],
)
async def test_odd_request_shapes_are_refused(kwargs: dict, status: int, code: str) -> None:  # type: ignore[type-arg]
    async with client(bare_app()) as c:
        r = await c.get("/api/v1/things", **kwargs)
    assert (r.status_code, r.json()["error"]["code"]) == (status, code)


async def test_unknown_methods_are_refused() -> None:
    async with client(bare_app()) as c:
        r = await c.request("TRACE", "/api/v1/things")
    assert (r.status_code, r.json()["error"]["code"]) == (405, "METHOD_NOT_ALLOWED")


async def test_bodies_over_the_limit_are_413() -> None:
    app = bare_app(GatewayConfig(max_body_bytes=100, body_limits=((r"^/api/v1/big$", 1000),)))

    @app.post("/api/v1/big")
    async def big(body: dict[str, str]) -> dict[str, str]:
        return {"ok": "big"}

    async with client(app) as c:
        small = await c.post("/api/v1/things", json={"a": "x" * 200})
        large = await c.post("/api/v1/big", json={"a": "x" * 200})
    assert (small.status_code, small.json()["error"]["code"]) == (413, "PAYLOAD_TOO_LARGE")
    assert large.status_code == 200


# --- load shedding and deadlines --------------------------------------------------------


async def test_over_max_in_flight_one_request_is_shed() -> None:
    app = bare_app(GatewayConfig(max_in_flight=3))
    async with client(app) as c:
        calls = [c.get("/api/v1/slow", params={"seconds": 0.3}) for _ in range(4)]
        answers = await asyncio.gather(*calls, c.get("/health"))
    codes = sorted(r.status_code for r in answers[:4])
    assert codes == [200, 200, 200, 503]
    shed = next(r for r in answers if r.status_code == 503)
    assert (shed.json()["error"]["code"], shed.headers["Retry-After"]) == ("SERVER_BUSY", "2")
    assert answers[4].status_code == 200  # health is never shed


async def test_one_address_cannot_take_every_place() -> None:
    app = bare_app(GatewayConfig(max_in_flight=4, max_in_flight_per_client=2))
    async with client(app) as greedy, client(app, "10.0.0.2") as other:
        calls = [greedy.get("/api/v1/slow", params={"seconds": 0.3}) for _ in range(5)]
        *mine, theirs = await asyncio.gather(
            *calls, other.get("/api/v1/slow", params={"seconds": 0.1})
        )
        assert sorted(r.status_code for r in mine) == [200, 200, 503, 503, 503]
        assert theirs.status_code == 200
        assert (await greedy.get("/api/v1/things")).status_code == 200  # places come back


async def test_a_body_that_never_ends_holds_a_place_and_times_out() -> None:
    """Without a stated size: read inside the load limit and the deadline, not before them."""
    app = bare_app(GatewayConfig(request_budget_seconds=0.2, max_in_flight=1))

    async def forever() -> AsyncIterator[bytes]:
        yield b"{"
        await asyncio.sleep(1)
        yield b"}"

    async with client(app) as c:
        stalled = asyncio.create_task(
            c.post(
                "/api/v1/things", content=forever(), headers={"Content-Type": "application/json"}
            )
        )
        await asyncio.sleep(0.05)
        assert (await c.get("/api/v1/things")).status_code == 503
        r = await stalled
    assert (r.status_code, r.json()["error"]["code"]) == (504, "TIMEOUT")


async def test_a_slow_request_gets_504() -> None:
    app = bare_app(GatewayConfig(request_budget_seconds=0.2))
    async with client(app) as c:
        r = await c.get("/api/v1/slow", params={"seconds": 2})
        assert (r.status_code, r.json()["error"]["code"]) == (504, "TIMEOUT")
        assert r.json()["error"]["request_id"] == r.headers["X-Request-ID"]
        assert (await c.get("/api/v1/slow", params={"seconds": 0.01})).status_code == 200


async def test_a_route_can_have_its_own_budget() -> None:
    app = bare_app(GatewayConfig(request_budget_seconds=0.1))

    @app.get("/api/v1/long", dependencies=[budget(1.0)])
    async def long() -> dict[str, str]:
        await asyncio.sleep(0.3)
        return {"ok": "long"}

    async with client(app) as c:
        assert (await c.get("/api/v1/long")).status_code == 200


async def test_work_after_the_answer_is_not_cut_off() -> None:
    from fastapi import BackgroundTasks

    app: FastAPI = bare_app(GatewayConfig(request_budget_seconds=0.1))
    done: list[bool] = []

    async def later() -> None:
        await asyncio.sleep(0.3)
        done.append(True)

    @app.post("/api/v1/later")
    async def queue(tasks: BackgroundTasks) -> dict[str, str]:
        tasks.add_task(later)
        return {"ok": "queued"}

    async with client(app) as c:
        assert (await c.post("/api/v1/later")).status_code == 200
    assert done == [True]


async def test_this_machine_is_never_blocked_by_itself() -> None:

    source = Blocks()
    blocker = AutoBlocker(
        BlockList(source, GatewayMetrics()), RateLimiter(), threshold=1, seconds=60
    )
    assert await blocker.limited("127.0.0.1") is False
    assert await blocker.limited("203.0.113.1") is True
    assert source.added == [("203.0.113.1", "auto")]


async def test_refusals_add_up_over_copies_and_block_once() -> None:
    from app.gateway import GatewayMetrics
    from app.gateway.protect import AutoBlocker, BlockList

    source, together = Blocks(), RateLimiter()
    copies = [
        AutoBlocker(BlockList(source, GatewayMetrics()), together, threshold=4, seconds=60)
        for _ in range(2)
    ]
    blocked = [await copies[i % 2].limited("203.0.113.1") for i in range(5)]
    assert blocked == [False, False, False, True, False]
    assert source.added == [("203.0.113.1", "auto")]


async def test_a_database_that_hangs_does_not_hold_a_direct_call_with_a_key() -> None:
    """The key is checked before the request's own time limit begins."""

    async def hangs(request: Request) -> bool:
        await asyncio.sleep(5)
        return True

    app = Starlette(routes=[Route("/api/v1/things", lambda r: PlainTextResponse("ok"))])
    lock = OriginLock(app, "enforce", GatewayMetrics(), accept=hangs, patience=0.1)
    async with (
        asyncio.timeout(2),
        AsyncClient(transport=ASGITransport(app=lock), base_url="http://test") as c,
    ):
        r = await c.get("/api/v1/things")
    assert (r.status_code, r.json()["error"]["code"]) == (503, "SERVER_BUSY")


async def test_a_reading_that_was_ended_from_outside_is_replaced() -> None:
    source = SlowBlocks(["203.0.113.1"])
    blocks = BlockList(source, GatewayMetrics(), patience=0.05)
    assert not await blocks.blocked("203.0.113.1")
    assert blocks._reading is not None
    blocks._reading.cancel()
    source.answers.set()
    await asyncio.sleep(0.01)
    assert await blocks.blocked("203.0.113.1")


async def test_no_cache_reads_every_time() -> None:
    source = Blocks(["203.0.113.1"])
    blocks = BlockList(source, GatewayMetrics(), cache_seconds=0)
    assert await blocks.blocked("203.0.113.1")
    assert await blocks.blocked("203.0.113.1")
    assert source.reads == 2
