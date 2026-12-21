"""Per-request values that code deep inside a request can read without being handed the request."""

import asyncio
from contextvars import ContextVar

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)
# The event loop's clock time at which the current request's budget runs out.
deadline_ctx: ContextVar[float | None] = ContextVar("deadline", default=None)


def remaining_budget() -> float | None:
    """Seconds the current request has left, or None outside a request (jobs, scripts)."""
    deadline = deadline_ctx.get()
    if deadline is None:
        return None
    return max(0.0, deadline - asyncio.get_running_loop().time())
