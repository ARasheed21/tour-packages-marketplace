"""Steps that protect the app: origin lock, block list, security headers, request shape, load
shedding and deadlines (GW§6.3 to §6.6). Each works on a bare Starlette app."""

import asyncio
import contextvars
import ipaddress
import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta
from typing import Any

import structlog
from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection, Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.gateway.client import client_ip
from app.gateway.clock import Clock, utc_now
from app.gateway.config import OriginLockMode
from app.gateway.errors import error_response
from app.gateway.metrics import GatewayMetrics
from app.gateway.ports import BlockListSource, Counts
from app.gateway.routes import CACHE_KEY, TIMEOUT_KEY
from app.gateway.state import deadline_ctx

log = structlog.get_logger("gateway")

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def _starts(path: str, prefixes: Sequence[str]) -> bool:
    return any(path == p or path.startswith(p.rstrip("/") + "/") for p in prefixes)


async def _refuse(
    scope: Scope, receive: Receive, send: Send, status: int, code: str, message: str, **h: str
) -> None:
    response = error_response(status, code, message, headers=dict(h) or None)
    await response(scope, receive, send)


async def _busy(scope: Scope, receive: Receive, send: Send) -> None:
    text = "The server is busy. Please try again in a moment."
    await _refuse(scope, receive, send, 503, "SERVER_BUSY", text, **{"Retry-After": "2"})


# --- origin lock (GW§6.3) -----------------------------------------------------------------


class OriginLock:
    """API calls that did not come through the edge: counted and logged in `report`, refused in
    `enforce`. The exempt paths are always open (health, metrics, jobs, docs)."""

    def __init__(
        self,
        app: ASGIApp,
        mode: OriginLockMode,
        metrics: GatewayMetrics,
        api_prefix: str = "/api/",
        exempt: Sequence[str] = (),
        accept: Callable[[Request], Awaitable[bool]] | None = None,
        patience: float = 5.0,
    ) -> None:
        self.app = app
        self.mode = mode
        # Direct calls this accepts anyway, in `enforce`: machines with a working API key.
        self.accept = accept
        self.patience = patience  # seconds for `accept`: the request's time limit begins later
        self.metrics = metrics
        self.api_prefix = api_prefix
        self.exempt = tuple(exempt)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and self.mode != "off" and self._direct(scope):
            try:
                async with asyncio.timeout(self.patience):
                    refused = self.mode == "enforce" and not await self._accepted(scope, receive)
            except TimeoutError:
                self.metrics.rejected("timeout")
                await _busy(scope, receive, send)
                return
            if refused:
                self.metrics.rejected("origin")
                await _refuse(
                    scope, receive, send, 403, "EDGE_REQUIRED", "Use the website's address."
                )
                return
            if self.mode == "report":
                self.metrics.rejected("origin_report")
                log.warning("origin_direct_call", method=scope["method"], path=scope["path"])
        await self.app(scope, receive, send)

    async def _accepted(self, scope: Scope, receive: Receive) -> bool:
        if self.accept is None:
            return False
        return await self.accept(Request(scope, receive))

    def _direct(self, scope: Scope) -> bool:
        path: str = scope["path"]
        if not path.startswith(self.api_prefix) or _starts(path, self.exempt):
            return False
        if scope["method"] == "OPTIONS":  # preflights carry no secrets
            return False
        return not scope.get("state", {}).get("edge")


# --- block list (GW§6.4) ------------------------------------------------------------------


READ_SECONDS = 30.0  # then a reading is given up, and the next one can start


class BlockList:
    """The blocked networks, read from the app's source at most once a minute. If reading
    fails, the last list stays (fail open), with a metric and a warning. It stays as well when
    reading takes longer than `patience`: this comes before a request's time limit, so a
    database that hangs would hold up every visitor for as long as it likes. Just after a start
    there is no last list, and nobody is blocked until the first one is read."""

    def __init__(
        self,
        source: BlockListSource | None,
        metrics: GatewayMetrics,
        cache_seconds: float = 60.0,
        clock: Clock = utc_now,
        patience: float = 1.0,
    ) -> None:
        self.source = source
        self.metrics = metrics
        self.cache_seconds = cache_seconds
        self.patience = patience
        self.clock = clock
        self._networks: list[Network] = []
        self._loaded_at: float | None = None
        self._reading: asyncio.Task[None] | None = None
        self._reading_since = 0.0

    def invalidate(self) -> None:
        """Read again on the next request, such as after an admin added a block."""
        self._loaded_at = None
        self._reading = None  # what is being read may be from before it

    async def networks(self) -> list[Network]:
        if self.source is None:
            return []
        now = time.monotonic()
        if self._loaded_at is not None and now - self._loaded_at < self.cache_seconds:
            return self._networks
        if self._reading is None or self._reading.done():
            self._reading_since = now
            # Not in this request's context: the reading can outlive it, and is for everybody.
            self._reading = asyncio.create_task(
                self._read(self.source), context=contextvars.Context()
            )
        left = self._reading_since + self.patience - now
        if left > 0:  # `wait` neither cancels the reading nor raises
            await asyncio.wait({self._reading}, timeout=left)
        return self._networks

    async def _read(self, source: BlockListSource) -> None:
        found = None
        try:
            async with asyncio.timeout(READ_SECONDS):
                found = [ipaddress.ip_network(n, strict=False) for n in await source.networks()]
        except Exception as exc:
            self.metrics.rejected("block_list_error")
            log.warning("block_list_unavailable", error=type(exc).__name__)
        if self._reading is not asyncio.current_task():
            return  # a newer one is on its way
        if found is not None:
            self._networks = found
        # Also after a failure: try again in a minute, not at once.
        self._loaded_at = time.monotonic()
        self._reading = None

    async def blocked(self, host: str | None) -> bool:
        if not host:
            return False
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return False
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return any(address in network for network in await self.networks())

    async def block(self, network: str, reason: str, seconds: int) -> None:
        if self.source is None:
            return
        await self.source.add_temporary(network, reason, self.clock() + timedelta(seconds=seconds))
        self.invalidate()


class BlockListGuard:
    def __init__(
        self, app: ASGIApp, blocks: BlockList, metrics: GatewayMetrics, exempt: Sequence[str]
    ) -> None:
        self.app = app
        self.blocks = blocks
        self.metrics = metrics
        self.exempt = tuple(exempt)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not _starts(scope["path"], self.exempt):
            client = scope.get("client")
            if await self.blocks.blocked(client[0] if client else None):
                self.metrics.rejected("blocked")
                await _refuse(
                    scope, receive, send, 403, "BLOCKED", "Requests from here are blocked."
                )
                return
        await self.app(scope, receive, send)


class AutoBlocker:
    """Counts rate-limited auth requests per address, over all copies of the app. At every
    `threshold`-th within an hour the address is blocked for a while (GW§6.4)."""

    WINDOW = 3600

    def __init__(self, blocks: BlockList, counts: Counts, threshold: int, seconds: int) -> None:
        self.blocks = blocks
        self.counts = counts
        self.threshold = threshold
        self.seconds = seconds

    async def limited(self, network: str) -> bool:
        """Count one; True when this one blocked the network. Never this machine itself."""
        if _loopback(network):
            return False
        # Exactly one request gets each number, so two copies never block for the same one.
        if await self.counts.add(f"refused/{network}", self.WINDOW) % self.threshold:
            return False
        try:
            await self.blocks.block(network, "auto", self.seconds)
        except Exception as exc:
            log.warning("auto_block_failed", error=type(exc).__name__)
            return False
        log.warning("auto_blocked", seconds=self.seconds)
        return True


def _loopback(network: str) -> bool:
    try:
        return ipaddress.ip_network(network, strict=False).is_loopback
    except ValueError:
        return False


# --- security headers (GW§6.5) --------------------------------------------------------------


API_CSP = "default-src 'none'; frame-ancestors 'none'"


class SecurityHeaders:
    def __init__(
        self,
        app: ASGIApp,
        hsts: bool,
        api_prefix: str = "/api/",
        csp_exempt: Sequence[str] = ("/docs", "/redoc"),
    ) -> None:
        self.app = app
        self.hsts = hsts
        self.api_prefix = api_prefix
        self.csp_exempt = tuple(csp_exempt)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]
        csp = not _starts(path, self.csp_exempt)
        api = path.startswith(self.api_prefix)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "no-referrer")
                headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
                if csp:
                    headers.setdefault("Content-Security-Policy", API_CSP)
                if api:
                    # Set by the route's cache_public() marker. An error is never kept.
                    public = scope.get("state", {}).get(CACHE_KEY)
                    keep = public if public and message["status"] == 200 else "no-store"
                    headers.setdefault("Cache-Control", keep)
                if self.hsts:
                    headers.setdefault(
                        "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
                    )
            await send(message)

        await self.app(scope, receive, send_with_headers)


# --- request shape (GW§6.5) -----------------------------------------------------------------


BodyLimits = Sequence[tuple[re.Pattern[str], int]]
_JSON = re.compile(r"^application/([\w.+-]+\+)?json\s*(;.*)?$", re.IGNORECASE)


class RequestShape:
    """Turn away what no route takes, before anything reads the body: unknown methods, very
    long addresses, too many query parameters or header bytes, bodies over the limit (413,
    also when streamed without Content-Length), and API bodies that are not JSON (415).

    `limits`: bigger limits for some paths, such as file uploads; the first match counts.
    `raw_paths`: API paths that take other content types, such as a file sent as the body."""

    def __init__(
        self,
        app: ASGIApp,
        limits: BodyLimits = (),
        *,
        max_body: int = 1_048_576,
        raw_paths: Sequence[re.Pattern[str]] = (),
        api_prefix: str = "/api/",
        max_url: int = 2048,
        max_query_params: int = 50,
        max_header_bytes: int = 16_384,
        methods: frozenset[str] | None = None,
        metrics: GatewayMetrics | None = None,
    ) -> None:
        self.app = app
        self.limits = list(limits)
        self.max_body = max_body
        self.raw_paths = list(raw_paths)
        self.api_prefix = api_prefix
        self.max_url = max_url
        self.max_query_params = max_query_params
        self.max_header_bytes = max_header_bytes
        self.methods = methods
        self.metrics = metrics

    def _limit_for(self, path: str) -> int:
        return next((n for pattern, n in self.limits if pattern.match(path)), self.max_body)

    def _rejected(self, reason: str) -> None:
        if self.metrics is not None:
            self.metrics.rejected(reason)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        refusal = self._shape(scope)
        if refusal is not None:
            self._rejected("bad_shape")
            await _refuse(scope, receive, send, *refusal)
            return
        headers = dict(scope["headers"])
        length = headers.get(b"content-length")
        if self._wrong_type(scope, headers, length):
            self._rejected("unsupported_type")
            await _refuse(
                scope,
                receive,
                send,
                415,
                "UNSUPPORTED_MEDIA_TYPE",
                "Send the body as application/json.",
            )
            return
        limit = self._limit_for(scope["path"])
        if length is not None and length.isdigit() and int(length) > limit:
            await self._too_large(scope, receive, send)
            return
        if length is not None:
            await self.app(scope, receive, send)
            return

        await self._counted(scope, receive, send, limit)

    async def _counted(self, scope: Scope, receive: Receive, send: Send, limit: int) -> None:
        """No Content-Length (chunked): count the body while the app reads it, inside the load
        limit and the deadline. Past the limit the app sees the client gone, and whatever it
        answers becomes a 413."""
        received = 0
        too_large = started = False

        async def counting_receive() -> Message:
            nonlocal received, too_large
            if too_large:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    too_large = True
                    return {"type": "http.disconnect"}
            return message

        async def watched_send(message: Message) -> None:
            nonlocal started
            if too_large and not started:
                return
            started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, watched_send)
        except Exception:
            if not too_large or started:
                raise
        if too_large and not started:
            await self._too_large(scope, receive, send)

    def _shape(self, scope: Scope) -> tuple[int, str, str] | None:
        if self.methods is not None and scope["method"] not in self.methods:
            return 405, "METHOD_NOT_ALLOWED", "This method is not supported."
        query: bytes = scope.get("query_string", b"")
        if len(scope.get("raw_path") or scope["path"].encode()) + len(query) > self.max_url:
            return 414, "URI_TOO_LONG", "The address is too long."
        if query and query.count(b"&") + 1 > self.max_query_params:
            return 414, "URI_TOO_LONG", "The address has too many query parameters."
        size = sum(len(k) + len(v) + 4 for k, v in scope["headers"])
        if size > self.max_header_bytes:
            return 431, "HEADERS_TOO_LARGE", "The request's headers are too large."
        return None

    def _wrong_type(self, scope: Scope, headers: dict[bytes, bytes], length: bytes | None) -> bool:
        if not scope["path"].startswith(self.api_prefix):
            return False
        if scope["method"] not in ("POST", "PUT", "PATCH", "DELETE"):
            return False
        has_body = (length is not None and length not in (b"0", b"")) or (
            length is None and b"chunked" in headers.get(b"transfer-encoding", b"")
        )
        if not has_body:
            return False
        if any(pattern.match(scope["path"]) for pattern in self.raw_paths):
            return False
        content_type = headers.get(b"content-type", b"").decode("latin-1")
        # None given: FastAPI reads JSON anyway, as it always has.
        return bool(content_type) and not _JSON.match(content_type)

    async def _too_large(self, scope: Scope, receive: Receive, send: Send) -> None:
        self._rejected("too_large")
        await _refuse(
            scope, receive, send, 413, "PAYLOAD_TOO_LARGE", "The request body is too large."
        )


# Compatibility: the body limit's old name.
BodySizeLimitMiddleware = RequestShape


# --- load shedding and deadlines (GW§6.6) ---------------------------------------------------


class LoadShedder:
    """At most `max_in_flight` requests inside; the next ones get 503 at once instead of
    queueing for the small database pool. One address gets at most `max_per_client` of the
    places, so nobody can take them all with requests that never finish. Health and metrics
    are always answered."""

    def __init__(
        self,
        app: ASGIApp,
        max_in_flight: int,
        metrics: GatewayMetrics,
        exempt: Sequence[str] = (),
        max_per_client: int | None = None,
    ) -> None:
        self.app = app
        self.max_in_flight = max_in_flight
        self.max_per_client = max_per_client
        self.metrics = metrics
        self.exempt = tuple(exempt)
        self.in_flight = 0
        self._by_client: Counter[str] = Counter()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or _starts(scope["path"], self.exempt):
            await self.app(scope, receive, send)
            return
        who = client_ip(HTTPConnection(scope))
        greedy = self.max_per_client is not None and self._by_client[who] >= self.max_per_client
        if greedy or self.in_flight >= self.max_in_flight:
            self.metrics.rejected("shed_client" if greedy else "shed")
            scope.setdefault("state", {})["shed"] = True
            await _busy(scope, receive, send)
            return
        self.in_flight += 1
        self._by_client[who] += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.in_flight -= 1
            self._by_client[who] -= 1
            if not self._by_client[who]:
                del self._by_client[who]


class Deadline:
    """Every request has a budget. Over it, the handler is cancelled (its database session
    rolls back) and the answer is 504, or the connection is closed if the answer had started.
    A route can change its budget with the `budget()` marker."""

    def __init__(self, app: ASGIApp, seconds: float, metrics: GatewayMetrics) -> None:
        self.app = app
        self.seconds = seconds
        self.metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state: dict[str, Any] = scope.setdefault("state", {})
        loop = asyncio.get_running_loop()
        started_at = loop.time()
        answer_started = False

        async def watched_send(message: Message) -> None:
            nonlocal answer_started
            if message["type"] == "http.response.start":
                answer_started = True
            elif message["type"] == "http.response.body" and not message.get("more_body"):
                # Answered: what runs after it (background tasks) is not held to the budget.
                timeout.reschedule(None)
                deadline_ctx.set(None)
            await send(message)

        token = deadline_ctx.set(started_at + self.seconds)
        timeout = asyncio.timeout_at(started_at + self.seconds)
        state[TIMEOUT_KEY] = timeout
        state["gateway_started"] = started_at
        try:
            async with timeout:
                await self.app(scope, receive, watched_send)
        except TimeoutError:
            if not timeout.expired():
                raise  # the app's own timeout, such as the database's: not ours to answer
            self.metrics.rejected("timeout")
            state["timed_out"] = True
            log.warning("request_timed_out", method=scope["method"], path=scope["path"])
            if answer_started:
                raise
            await _refuse(
                scope, receive, send, 504, "TIMEOUT", "The request took too long. Try again."
            )
        finally:
            deadline_ctx.reset(token)
            state.pop(TIMEOUT_KEY, None)
