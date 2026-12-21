"""Route markers: small dependencies a route lists in `dependencies=[...]` to tell the gateway
something about itself. They run inside the request, so they need no route table."""

from typing import Any

from fastapi import Depends
from starlette.requests import Request

from app.gateway.state import deadline_ctx

TIMEOUT_KEY = "gateway_timeout"  # the request's asyncio.Timeout, set by the Deadline step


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


def add_header(request: Request, name: str, value: str) -> None:
    """A header for this request's answer, whatever the route returns."""
    request.scope.setdefault("state", {}).setdefault("gateway_headers", {})[name] = value
