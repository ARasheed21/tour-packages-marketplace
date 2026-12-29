"""Calls to outside services (GW§6.9): timeouts always, retries only when safe, a circuit
breaker and a concurrency cap per service, and a metric and log line per call."""

import asyncio
import random
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import httpx
import structlog

from app.gateway.errors import GatewayError
from app.gateway.metrics import GatewayMetrics
from app.gateway.state import remaining_budget
from app.gateway.tracing import SpanKind, failed, span

log = structlog.get_logger("outbound")

CircuitState = Literal["closed", "open", "half_open"]
_RETRY_STATUSES = frozenset({429, 502, 503, 504})


class UpstreamUnavailable(GatewayError):
    def __init__(self, service: str) -> None:
        super().__init__("UPSTREAM_UNAVAILABLE", "An outside service is not answering.", 502)
        self.service = service


class UpstreamTimeout(GatewayError):
    def __init__(self, service: str) -> None:
        super().__init__("UPSTREAM_TIMEOUT", "An outside service took too long.", 504)
        self.service = service


class CircuitBreaker:
    """Opens after `failures` failures within `window` seconds, stays open `open_for` seconds,
    then lets one trial call through (half open): success closes it, failure opens it again."""

    def __init__(
        self,
        failures: int = 5,
        window: float = 30.0,
        open_for: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failures = failures
        self.window = window
        self.open_for = open_for
        self.clock = clock
        self._recent: deque[float] = deque()
        self._opened_at: float | None = None
        self._trial_running = False

    @classmethod
    def disabled(cls) -> "CircuitBreaker":
        """Never opens: for a service whose caller already has its own breaker."""
        return cls(failures=0)

    @property
    def state(self) -> CircuitState:
        if self.failures <= 0 or self._opened_at is None:
            return "closed"
        if self.clock() - self._opened_at >= self.open_for:
            return "half_open"
        return "open"

    def allow(self) -> bool:
        if self.failures <= 0:
            return True
        state = self.state
        if state == "closed":
            return True
        if state == "half_open" and not self._trial_running:
            self._trial_running = True
            return True
        return False

    def release(self) -> None:
        """The trial call ended without an answer about the service: let the next call try."""
        self._trial_running = False

    def success(self) -> None:
        self._recent.clear()
        self._opened_at = None
        self._trial_running = False

    def failure(self) -> None:
        if self.failures <= 0:
            return
        now = self.clock()
        if self._trial_running or self.state == "half_open":
            self._opened_at = now
            self._trial_running = False
            return
        self._recent.append(now)
        while self._recent and now - self._recent[0] > self.window:
            self._recent.popleft()
        if len(self._recent) >= self.failures:
            self._opened_at = now
            self._recent.clear()


@dataclass(frozen=True)
class RetryPolicy:
    """Up to `attempts` more tries, with exponential backoff and full jitter."""

    attempts: int = 2
    base: float = 0.2
    cap: float = 2.0

    def delay(self, attempt: int, retry_after: float | None = None) -> float:
        if retry_after is not None:
            return min(retry_after, self.cap * 4)
        return random.uniform(0, min(self.cap, self.base * 2**attempt))


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After", "")
    return float(value) if value.isdigit() else None


class ResilientClient:
    """One per outside service. `request(..., safe=True)` may be retried: use it only for
    calls that do no harm when repeated (GET, or a POST the service makes idempotent).

    `timeout` starts again with every step and piece of an answer. `total` is for one whole try,
    without the wait for a free place, and going over it counts as a failure of the service."""

    def __init__(
        self,
        service: str,
        *,
        timeout: httpx.Timeout | float = 10.0,
        total: float | None = None,
        retry: RetryPolicy | None = None,
        breaker: CircuitBreaker | None = None,
        max_concurrency: int = 4,
        transport: httpx.AsyncBaseTransport | None = None,
        follow_redirects: bool = False,
        metrics: GatewayMetrics | None = None,
    ) -> None:
        self.service = service
        self.timeout = (
            timeout if isinstance(timeout, httpx.Timeout) else httpx.Timeout(timeout, connect=3.0)
        )
        self.total = total
        self.retry = retry or RetryPolicy()
        self.breaker = breaker or CircuitBreaker()
        self._slots = asyncio.Semaphore(max_concurrency)
        self.transport = transport
        self.follow_redirects = follow_redirects
        self.metrics = metrics

    def _record(self, outcome: str, started: float, status: int | None = None) -> None:
        seconds = time.perf_counter() - started
        if self.metrics is not None:
            self.metrics.outbound(self.service, outcome, None if outcome == "open" else seconds)
            self.metrics.circuit(self.service, self.breaker.state)
        log.info(
            "outbound_call",
            service=self.service,
            outcome=outcome,
            status=status,
            duration_ms=round(seconds * 1000, 1),
        )

    async def request(
        self, method: str, url: str, *, safe: bool = False, **kwargs: Any
    ) -> httpx.Response:
        tries = 1 + (self.retry.attempts if safe else 0)
        for attempt in range(tries):
            last = attempt == tries - 1
            trial = self.breaker.state != "closed"
            if not self.breaker.allow():
                self._record("open", time.perf_counter())
                raise UpstreamUnavailable(self.service)
            started = time.perf_counter()
            try:
                with span(f"{method} {self.service}", kind=SpanKind.CLIENT) as current:
                    response = await self._once(method, url, **kwargs)
                    current.set_attribute("http.response.status_code", response.status_code)
                    if response.status_code >= 500:
                        failed(current, str(response.status_code))
            except (httpx.TransportError, TimeoutError) as exc:
                self.breaker.failure()
                self._record("timeout" if _is_timeout(exc) else "error", started)
                if last or not self._time_left_for(self.retry.delay(attempt)):
                    raise
                await asyncio.sleep(self.retry.delay(attempt))
                continue
            except BaseException:
                # Cancelled, out of time before the call, or a bad request of ours. A trial that
                # is never handed back would keep the circuit open until the next restart.
                if trial:
                    self.breaker.release()
                raise
            if response.status_code >= 500:
                self.breaker.failure()
                self._record("error", started, response.status_code)
            else:
                self.breaker.success()
                self._record(
                    "ok" if response.is_success else "refused", started, response.status_code
                )
            if safe and not last and response.status_code in _RETRY_STATUSES:
                wait = self.retry.delay(attempt, _retry_after(response))
                if self._time_left_for(wait):
                    await asyncio.sleep(wait)
                    continue
            return response
        raise AssertionError("unreachable")  # pragma: no cover

    async def _once(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        left = remaining_budget()
        if left is not None and left <= 0:
            raise UpstreamTimeout(self.service)
        async with (
            self._slots,
            httpx.AsyncClient(
                timeout=self.timeout,
                transport=self.transport,
                follow_redirects=self.follow_redirects,
            ) as client,
        ):
            # Never past the caller's deadline.
            limits = [limit for limit in (left, self.total) if limit is not None]
            async with asyncio.timeout(min(limits, default=None)):
                return await client.request(method, url, **kwargs)

    @staticmethod
    def _time_left_for(wait: float) -> bool:
        left = remaining_budget()
        return left is None or left > wait + 1.0

    async def post(self, url: str, *, safe: bool = False, **kwargs: Any) -> httpx.Response:
        return await self.request("POST", url, safe=safe, **kwargs)

    async def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("GET", url, safe=True, **kwargs)


def _is_timeout(exc: BaseException) -> bool:
    return isinstance(exc, (httpx.TimeoutException, TimeoutError))
