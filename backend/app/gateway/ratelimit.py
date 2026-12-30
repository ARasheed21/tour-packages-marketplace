"""Declared rate limits (GW§6.7): named policies with a key, checked by a route dependency or
in a handler. Every copy of the app counts in its own memory. The policies marked `shared` are
counted for all copies together, if there is a store for that: Postgres."""

import asyncio
import math
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import cache
from hashlib import blake2b
from itertools import groupby
from typing import Annotated, Any, ClassVar, Literal, NamedTuple, Protocol

import structlog
from fastapi import Depends, Request
from limits import RateLimitItem, parse_many
from limits.aio.storage import MemoryStorage
from limits.aio.strategies import FixedWindowRateLimiter, MovingWindowRateLimiter
from sqlalchemy import TextClause, text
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
    # Counted for all copies together. For what must not double with a second copy: guessing
    # passwords, sending emails, spending money. It costs a trip to the database.
    shared: bool = False

    @property
    def items(self) -> tuple[RateLimitItem, ...]:
        return _items(self.limits)


class Window(NamedTuple):
    allowed: bool
    remaining: int
    reset_at: float  # epoch seconds


class Count(NamedTuple):
    """One more for this key, and how many it may have."""

    item: RateLimitItem
    key: str
    algorithm: Algorithm


class RateStore(Protocol):
    async def hit_all(self, counts: Sequence[Count]) -> list[Window]:
        """Counts them in this order and ends with the first that is refused. If the later ones
        were counted as well, one address could use up the limit of somebody else's email."""
        ...

    async def add(self, key: str, seconds: int) -> int:
        """Count one, and return how many there are in this window of time."""
        ...

    async def count(self, key: str, seconds: int) -> int: ...


class MemoryStore:
    """Exact in one copy of the app. A deploy starts the counts again."""

    def __init__(self) -> None:
        self._storage = MemoryStorage()
        self._limiters = {
            "fixed": FixedWindowRateLimiter(self._storage),
            "moving": MovingWindowRateLimiter(self._storage),
        }

    async def hit_all(self, counts: Sequence[Count]) -> list[Window]:
        windows = []
        for item, key, algorithm in counts:
            limiter = self._limiters[algorithm]
            allowed = await limiter.hit(item, algorithm, key)
            stats = await limiter.get_window_stats(item, algorithm, key)
            windows.append(Window(allowed, stats.remaining, stats.reset_time))
            if not allowed:
                break
        return windows

    async def add(self, key: str, seconds: int) -> int:
        return await self._storage.incr(key, seconds)

    async def count(self, key: str, seconds: int) -> int:
        return await self._storage.get(key)


class PostgresStore:
    """For all copies together: an UNLOGGED counter table, one row per key and window. Fixed
    windows only; a moving policy is counted in fixed windows here. The database's clock says
    which window it is, because the copies' own clocks differ.

    `sessions` should have a few connections of their own, in autocommit. A request that is counted
    often holds a connection already, and if it needed a second one of the same pool, enough
    requests at once would all wait for each other."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        secret: bytes = b"",
        patience: float = 2.0,
    ) -> None:
        self.sessions = sessions
        self.patience = patience  # seconds. After them the limiter counts without us
        self._secret = blake2b(secret, digest_size=32).digest()

    async def hit_all(self, counts: Sequence[Count]) -> list[Window]:
        values: dict[str, Any] = {}
        for n, (item, key, _) in enumerate(counts):
            values |= {
                f"key{n}": self._name(f"{key}:{item}"),
                f"period{n}": item.get_expiry(),
                f"limit{n}": item.amount,
            }
        rows = await self._run(_counting(len(counts)), values)
        now = time.time()
        return [
            Window(count <= item.amount, max(0, item.amount - count), now + float(left))
            for (item, _, _), (_, count, left) in zip(counts, rows, strict=False)
        ]

    async def add(self, key: str, seconds: int) -> int:
        values = {"key0": self._name(key), "period0": seconds, "limit0": 0}
        [(_, count, _)] = await self._run(_counting(1), values)
        return int(count)

    async def count(self, key: str, seconds: int) -> int:
        rows = await self._run(_COUNTED, {"key": self._name(key), "period": seconds})
        return int(rows[0][0]) if rows else 0

    def _name(self, key: str) -> str:
        """The first part of the key says what is counted. The rest says who: an address or an
        email, which must not lie around in a table, and can be longer than an index takes."""
        kind = key.partition("/")[0]
        who = blake2b(key.encode(errors="replace"), key=self._secret, digest_size=16)
        return f"{kind[:60]}:{who.hexdigest()}"

    async def _run(self, statement: TextClause, values: dict[str, Any]) -> Sequence[Any]:
        async with asyncio.timeout(self.patience), self.sessions() as session:
            rows = (await session.execute(statement, values)).all()
            await session.commit()
        return rows

    async def cleanup(self, limit: int = 5000, batches: int = 40) -> int:
        """Delete what is over, in short steps. Returns how many."""
        gone = 0
        for _ in range(batches):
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
            deleted = int(getattr(result, "rowcount", 0) or 0)
            gone += deleted
            if deleted < limit:
                break
        return gone


_START = "to_timestamp(floor(extract(epoch FROM now()) / :period{n}) * :period{n})"

_COUNTED = text(f"""
    SELECT count FROM rate_limit_counters
    WHERE key = :key AND window_start = {_START.format(n="")}
""")


@cache
def _counting(counts: int) -> TextClause:
    """One statement for several counts. Each happens only if the one before it had room."""
    steps = [
        f"""
        c{n} AS (
            INSERT INTO rate_limit_counters (key, window_start, count, expires_at)
            SELECT :key{n}, at, 1, at + make_interval(secs => :period{n})
            FROM (SELECT {_START.format(n=n)} AS at) AS w
            {f"WHERE EXISTS (SELECT 1 FROM c{n - 1} WHERE count <= :limit{n - 1})" if n else ""}
            ON CONFLICT (key, window_start)
            DO UPDATE SET count = rate_limit_counters.count + 1
            RETURNING count, extract(epoch FROM expires_at - now()) AS seconds_left
        )"""
        for n in range(counts)
    ]
    found = " UNION ALL ".join(
        f"SELECT {n} AS n, count, seconds_left FROM c{n}" for n in range(counts)
    )
    return text(f"WITH {', '.join(steps)} {found} ORDER BY n")


Use = tuple[RatePolicy, tuple[str, ...]]  # a policy, and whom it counts


class RateLimiter:
    """Kept on `app.state.rate_limiter`. `store` counts the shared policies for all copies of the
    app. When it fails, or without one, this copy counts for itself: a broken limiter must not
    take the site down, and nobody gets unlimited tries. It is logged and counted."""

    def __init__(
        self,
        enabled: bool = True,
        store: RateStore | None = None,
        metrics: GatewayMetrics | None = None,
    ) -> None:
        self.enabled = enabled
        self.store = store
        self.metrics = metrics
        self._own = MemoryStore()

    async def hit(
        self, policy: RatePolicy, *identifiers: str, request: Request | None = None
    ) -> None:
        """Count one request; raise RateLimitedError when a limit is exceeded."""
        await self.hit_all((policy, identifiers), request=request)

    async def hit_all(self, *uses: Use, request: Request | None = None) -> None:
        """The same for several policies, in this order. Together they cost one trip to the store.
        Those after a refusal aren't counted."""
        if not self.enabled:
            return
        for policy, item, window in await self._windows(uses):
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
        windows = await self._windows([(policy, identifiers)])
        return all(window.allowed for _, _, window in windows)

    async def add(self, key: str, seconds: int) -> int:
        """Count something that has no limit of its own, for all copies together. The first part
        of the key, up to a slash, says what it is."""
        return await self._ask(True, lambda store: store.add(key, seconds))

    async def count(self, key: str, seconds: int) -> int:
        return await self._ask(True, lambda store: store.count(key, seconds))

    async def _windows(self, uses: Sequence[Use]) -> list[tuple[RatePolicy, RateLimitItem, Window]]:
        found: list[tuple[RatePolicy, RateLimitItem, Window]] = []
        for shared, group in groupby(uses, key=lambda use: use[0].shared):
            asked = [
                (policy, Count(item, "/".join((policy.name, *who)), policy.algorithm))
                for policy, who in group
                for item in policy.items
            ]
            counts = [count for _, count in asked]
            windows = await self._ask(shared, lambda store, c=counts: store.hit_all(c))  # type: ignore[misc]
            for (policy, count), window in zip(asked, windows, strict=False):
                found.append((policy, count.item, window))
            if not windows[-1].allowed:
                break
        return found

    async def _ask[T](self, shared: bool, question: Callable[[RateStore], Awaitable[T]]) -> T:
        if shared and self.store is not None:
            try:
                return await question(self.store)
            except Exception as exc:
                if self.metrics is not None:
                    self.metrics.rejected("limiter_error")
                log.warning("rate_limit_store_failed", error=type(exc).__name__)
        return await question(self._own)

    async def check_all(self, policies: Sequence[RatePolicy], request: Request) -> None:
        """Policies that find out by themselves whom they count."""
        gateway = gateway_of(request)
        principal = gateway.principal_key(request) if gateway else None
        uses = [(policy, await policy.key.parts(request, principal)) for policy in policies]
        known = [(policy, who) for policy, who in uses if who is not None]
        if known:
            await self.hit_all(*known, request=request)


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
        await limiter.check_all(policies, request)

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
