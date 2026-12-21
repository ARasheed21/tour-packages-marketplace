"""The outermost step: request id, trace id, timing, the access log, metrics, and the 500
envelope for anything unhandled (GW§6.1)."""

import os
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from uuid6 import uuid7

from app.gateway.errors import error_response
from app.gateway.metrics import GatewayMetrics
from app.gateway.state import request_id_ctx

_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")
log = structlog.get_logger("access")

# Facts other steps leave in scope["state"] for the access log.
LOG_FIELDS = (
    "principal_kind",
    "api_key_id",
    "rate_limited",
    "shed",
    "timed_out",
    "idempotent_replay",
    "version",
)

OnError = Callable[[Scope, Exception, str], Awaitable[None]]


def route_template(scope: Scope) -> str | None:
    """The full path template, such as /api/v1/tours/{tour_id}, or None if nothing matched.

    The matched route only knows its path below the prefix it was included with."""
    path: str | None = getattr(scope.get("route"), "path", None)
    if path is None:
        return None
    prefix = "/".join(scope["path"].split("/")[: -path.count("/")])
    return prefix + path


def new_request_id() -> str:
    return f"req_{uuid7().hex}"


def trace_id(scope: Scope) -> str:
    """From a valid W3C traceparent, else a new one. Logged, so a tracing backend fits later."""
    sent = _header(scope, b"traceparent")
    found = _TRACEPARENT.match(sent) if sent else None
    if found and found[1] != "0" * 32:
        return found[1]
    return os.urandom(16).hex()


def _header(scope: Scope, name: bytes) -> str:
    for key, value in scope["headers"]:
        if key == name:
            return str(value.decode("latin-1"))
    return ""


class RequestContext:
    """Assign or echo X-Request-ID, bind it to logs, log one access line per request.

    Also turns unhandled exceptions into the 500 envelope here, so the answer still carries the
    request id (Starlette's outer ServerErrorMiddleware would skip this step's headers)."""

    def __init__(
        self, app: ASGIApp, metrics: GatewayMetrics, on_error: OnError | None = None
    ) -> None:
        self.app = app
        self.metrics = metrics
        self.on_error = on_error

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = _header(scope, b"x-request-id")
        rid = incoming if _VALID_ID.match(incoming) else new_request_id()
        trace = trace_id(scope)
        token = request_id_ctx.set(rid)
        structlog.contextvars.bind_contextvars(request_id=rid)
        state: dict[str, Any] = scope.setdefault("state", {})
        start = time.perf_counter()
        status = 500
        started = False
        bytes_in = 0
        bytes_out = 0
        failure: Exception | None = None
        cut_off = False

        async def counting_receive() -> Message:
            nonlocal bytes_in
            message = await receive()
            bytes_in += len(message.get("body", b""))
            return message

        async def send_with_id(message: Message) -> None:
            nonlocal status, started, bytes_out
            if message["type"] == "http.response.start":
                started = True
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = rid
                elapsed = (time.perf_counter() - start) * 1000
                headers.setdefault("Server-Timing", f"app;dur={elapsed:.1f}")
                for name, value in state.get("gateway_headers", {}).items():
                    headers.setdefault(name, value)
            elif message["type"] == "http.response.body":
                bytes_out += len(message.get("body", b""))
            await send(message)

        self.metrics.in_flight(1)
        try:
            await self.app(scope, counting_receive, send_with_id)
        except Exception as exc:
            log.error("unhandled_exception", exc_info=exc)
            failure = exc
            cut_off = started  # too late for an error response
            if not cut_off:
                response = error_response(500, "INTERNAL_ERROR", "An unexpected error occurred.")
                await response(scope, receive, send_with_id)
        finally:
            self.metrics.in_flight(-1)
            seconds = time.perf_counter() - start
            route = route_template(scope)
            self.metrics.observe(scope["method"], route, status, seconds)
            user_id = state.get("user_id")  # set by the app when it knows the caller
            log.info(
                "request",
                method=scope["method"],
                path=scope["path"],
                route=route,
                status=status,
                duration_ms=round(seconds * 1000, 2),
                user_id=str(user_id) if user_id else None,
                trace_id=trace,
                bytes_in=bytes_in,
                bytes_out=bytes_out,
                edge=bool(state.get("edge")),
                **{name: state.get(name) for name in LOG_FIELDS},
            )
            structlog.contextvars.unbind_contextvars("request_id")
            request_id_ctx.reset(token)
        if failure is not None:
            if self.on_error is not None:
                await self.on_error(scope, failure, rid)
            if cut_off:
                raise failure
