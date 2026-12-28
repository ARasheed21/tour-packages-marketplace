"""Declared rate limits (GW§6.7): named policies with a key, checked by a route dependency or
in a handler. Counts live in a store: memory (one instance) or Postgres (several)."""

import math
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from typing import Annotated, Any, ClassVar, Literal, NamedTuple, Protocol

import structlog
from fastapi import Depends, Request
from limits import RateLimitItem, parse_many
from limits.aio.storage import MemoryStorage
from limits.aio.strategies import FixedWindowRateLimiter, MovingWindowRateLimiter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.gateway.client import client_ip
from app.gateway.errors import GatewayError
from app.gateway.metrics import GatewayMetrics
from app.gateway.routes import add_header
from app.gateway.runtime import gateway_of

log = structlog.get_logger("gateway")

Algorithm = Literal["fixed", "moving"]
_WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class RateLimitedError(GatewayError):
    def __init__(self, retry_after: int, policy: "RatePolicy | None" = None) -> None:
        super().__init__("RATE_LIMITED", "Too many requests. Please try again later.", 429)
        self.retry_after = retry_after
        self.policy = policy


@dataclass(frozen=True)
class Key:
    """Whom a policy counts. `ip`: the address (IPv6 by /64); `principal`: the signed-in
    caller, else the address; `global_`: everyone together; `field(name)`: a body field,
    lowercased; `ip_and(name)`: the address and a body field."""

    kind: Literal["ip", "principal", "global", "field", "ip_and"]
    field_name: str | None = None

    ip: ClassVar["Key"]
    principal: ClassVar["Key"]
    global_: ClassVar["Key"]

    @staticmethod
    def field(name: str) -> "Key":
        return Key("field", name)

    @staticmethod
    def ip_and(name: str) -> "Key":
        return Key("ip_and", name)

    async def parts(self, request: Request, principal: str | None) -> tuple[str, ...] | None:
        """None: this request is not counted by the policy (the field is missing)."""
        if self.kind == "global":
            return ()
        if self.kind == "ip":
            return (client_ip(request),)
        if self.kind == "principal":
            return (f"p:{principal}",) if principal else (client_ip(request),)
        value = await _body_field(request, self.field_name or "")
        if value is None:
            return None
        return (value,) if self.kind == "field" else (client_ip(request), value)


Key.ip = Key("ip")
Key.principal = Key("principal")
Key.global_ = Key("global")


async def _body_field(request: Request, name: str) -> str | None:
    try:
        body = await request.json()
    except Exception:
        return None
    value = body.get(name) if isinstance(body, dict) else None
    return value.strip().lower() if isinstance(value, str) and value.strip() else None


@cache
def _items(limits: str) -> tuple[RateLimitItem, ...]:
    return tuple(parse_many(limits))


@dataclass(frozen=True)
class RatePolicy:
    """`limits` may hold several, as in "10/minute;100/hour" (burst and sustained)."""

    name: str
    limits: str
    key: Key = Key.ip
    algorithm: Algorithm = "fixed"
    auto_block: bool = False  # repeated refusals count towards a temporary block

    @property
    def items(self) -> tuple[RateLimitItem, ...]:
        return _items(self.limits)


class Window(NamedTuple):
    allowed: bool
    remaining: int
    reset_at: float  # epoch seconds


class RateStore(Protocol):
    async def hit(self, item: RateLimitItem, key: str, algorithm: Algorithm) -> Window: ...


class MemoryStore:
    """Exact on one instance. A deploy starts the counts again."""

    def __init__(self) -> None:
        storage = MemoryStorage()
        self._limiters = {
            "fixed": FixedWindowRateLimiter(storage),
            "moving": MovingWindowRateLimiter(storage),
        }

    async def hit(self, item: RateLimitItem, key: str, algorithm: Algorithm) -> Window:
        limiter = self._limiters[algorithm]
        allowed = await limiter.hit(item, algorithm, key)
        stats = await limiter.get_window_stats(item, algorithm, key)
        return Window(allowed, stats.remaining, stats.reset_time)


class PostgresStore:
    """For more than one instance: an UNLOGGED counter table, one row per key and window.
    Fixed windows only; a moving policy is counted in fixed windows here."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def hit(self, item: RateLimitItem, key: str, algorithm: Algorithm) -> Window:
        period = item.get_expiry()
        now = time.time()
        start = math.floor(now / period) * period
        async with self.sessions() as session:
            count = (
                await session.execute(
                    text("""
                        INSERT INTO rate_limit_counters (key, window_start, count, expires_at)
                        VALUES (:key, :start, 1, :expires)
                        ON CONFLICT (key, window_start)
                        DO UPDATE SET count = rate_limit_counters.count + 1
                        RETURNING count
                    """),
                    {
                        "key": f"{key}:{item}",
                        "start": datetime.fromtimestamp(start, UTC),
                        "expires": datetime.fromtimestamp(start + period, UTC),
                    },
                )
            ).scalar_one()
            await session.commit()
        return Window(count <= item.amount, max(0, item.amount - count), start + period)

    async def cleanup(self, limit: int = 5000) -> int:
        async with self.sessions() as session:
            result = await session.execute(
                text("""
                    DELETE FROM rate_limit_counters WHERE ctid IN (
                        SELECT ctid FROM rate_limit_counters WHERE expires_at < now() LIMIT :n
                    )
                """),
                {"n": limit},
            )
            await session.commit()
        return int(getattr(result, "rowcount", 0) or 0)


class RateLimiter:
    """Kept on `app.state.rate_limiter`. A store that fails lets requests through (fail open):
    a broken limiter must not take the site down. It is logged and counted."""

    def __init__(
        self,
        enabled: bool = True,
        store: RateStore | None = None,
        metrics: GatewayMetrics | None = None,
    ) -> None:
        self.enabled = enabled
        self.store: RateStore = store or MemoryStore()
        self.metrics = metrics

    async def hit(
        self, policy: RatePolicy, *identifiers: str, request: Request | None = None
    ) -> None:
        """Count one request; raise RateLimitedError when a limit is exceeded."""
        if not self.enabled:
            return
        key = "/".join((policy.name, *identifiers))
        for item in policy.items:
            window = await self._hit(item, key, policy.algorithm)
            if window is None:
                return
            if request is not None:
                _remember(request, policy, item, window)
            if not window.allowed:
                if self.metrics is not None:
                    self.metrics.rejected("rate_limited")
                if request is not None:
                    request.scope.setdefault("state", {})["rate_limited"] = policy.name
                raise RateLimitedError(max(1, math.ceil(window.reset_at - time.time())), policy)

    async def allows(self, policy: RatePolicy, *identifiers: str) -> bool:
        """Count one use of something a request can go on without. Nobody is refused, so it is
        not reported as a refusal."""
        if not self.enabled:
            return True
        key = "/".join((policy.name, *identifiers))
        for item in policy.items:
            window = await self._hit(item, key, policy.algorithm)
            if window is not None and not window.allowed:
                return False
        return True

    async def _hit(self, item: RateLimitItem, key: str, algorithm: Algorithm) -> Window | None:
        """None: the store failed, and the request goes through."""
        try:
            return await self.store.hit(item, key, algorithm)
        except Exception as exc:
            if self.metrics is not None:
                self.metrics.rejected("limiter_error")
            log.warning("rate_limit_store_failed", error=type(exc).__name__)
            return None

    async def check(self, policy: RatePolicy, request: Request) -> None:
        gateway = gateway_of(request)
        principal = gateway.principal_key(request) if gateway else None
        parts = await policy.key.parts(request, principal)
        if parts is not None:
            await self.hit(policy, *parts, request=request)


def _remember(request: Request, policy: RatePolicy, item: RateLimitItem, window: Window) -> None:
    """The RateLimit headers name the policy with the fewest requests left."""
    state = request.scope.setdefault("state", {})
    best = state.get("gateway_rate_window")
    if best is not None and best[0] <= window.remaining:
        return
    state["gateway_rate_window"] = (window.remaining,)
    reset = max(0, math.ceil(window.reset_at - time.time()))
    add_header(
        request, "RateLimit-Policy", f'"{policy.name}";q={item.amount};w={item.get_expiry()}'
    )
    add_header(request, "RateLimit", f'"{policy.name}";r={window.remaining};t={reset}')


def get_rate_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.rate_limiter
    return limiter


RateLimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]


def rate_limit(*policies: RatePolicy) -> Any:
    """A route dependency. Dependencies run before the body is validated, so requests with
    missing or wrong fields count too. Only a body that is not JSON at all does not."""

    async def _limit(request: Request, limiter: RateLimiterDep) -> None:
        for policy in policies:
            await limiter.check(policy, request)

    _limit.gateway_policies = policies  # type: ignore[attr-defined]
    return Depends(_limit)


def limit_per_ip(item: RatePolicy, name: str | None = None) -> Callable[..., Awaitable[None]]:
    """The older form of `rate_limit(policy)` for a per-address policy: a bare callable."""

    async def _limit(request: Request, limiter: RateLimiterDep) -> None:
        await limiter.hit(item, client_ip(request), request=request)

    return _limit


async def default_limits(request: Request, limiter: RateLimiterDep) -> None:
    """Every API route's limits (GW§6.7): per address when signed out, per principal when
    signed in, and a tighter one for writes. Route policies add to these."""
    gateway = gateway_of(request)
    if gateway is None or not limiter.enabled:
        return
    defaults = gateway.config.default_limits
    principal = gateway.principal_key(request)
    who = f"p:{principal}" if principal else client_ip(request)
    if principal:
        await limiter.hit(RatePolicy("default-user", defaults.signed_in), who, request=request)
    else:
        await limiter.hit(RatePolicy("default-ip", defaults.anonymous), who, request=request)
    if request.method in _WRITES:
        await limiter.hit(RatePolicy("default-write", defaults.writes), who, request=request)
