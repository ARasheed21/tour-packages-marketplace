"""Route markers: small dependencies a route lists in `dependencies=[...]` to tell the gateway
something about itself. They run inside the request, so they need no route table."""

from typing import Any

from fastapi import Depends
from starlette.requests import Request

from app.gateway.state import deadline_ctx

TIMEOUT_KEY = "gateway_timeout"  # the request's asyncio.Timeout, set by the Deadline step

CACHE_KEY = "gateway_cache"  # the Cache-Control of a public route, read by SecurityHeaders


def budget(seconds: float) -> Any:
    """This route may take longer (or must be quicker) than the default request budget.

    Counted from the start of the request, like the default."""

    async def _budget(request: Request) -> None:
        state = request.scope.get("state", {})
        timeout = state.get(TIMEOUT_KEY)
        started = state.get("gateway_started")
        if timeout is not None and started is not None:
            timeout.reschedule(started + seconds)
            deadline_ctx.set(started + seconds)

    _budget.gateway_budget = seconds  # type: ignore[attr-defined]
    return Depends(_budget)


def cache_public(seconds: int = 60) -> Any:
    """Anyone may see this route's answer, and shared caches (the edge) may keep a 200 for so
    long. Browsers always ask again, so a person sees their own changes at once. Everything
    without this marker stays `no-store`."""

    async def _cache(request: Request) -> None:
        request.scope.setdefault("state", {})[CACHE_KEY] = f"public, max-age=0, s-maxage={seconds}"

    _cache.gateway_cache = seconds  # type: ignore[attr-defined]
    return Depends(_cache)


def add_header(request: Request, name: str, value: str) -> None:
    """A header for this request's answer, whatever the route returns."""
    request.scope.setdefault("state", {}).setdefault("gateway_headers", {})[name] = value


def no_store(request: Request) -> None:
    """Take a `cache_public` mark back, for an answer that should not outlive this request."""
    request.scope.get("state", {}).pop(CACHE_KEY, None)
