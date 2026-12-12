import re
import time
from contextvars import ContextVar

import structlog
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from uuid6 import uuid7

from app.core.alerts import ErrorAlerts
from app.core.metrics import Metrics

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
log = structlog.get_logger("access")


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


class RequestIdMiddleware:
    """Assign/echo X-Request-ID, bind it to logs, log one access line per request.

    Also converts unhandled exceptions into the 500 error envelope here, so the
    response still carries the request ID header (Starlette's outer
    ServerErrorMiddleware would bypass this middleware's header injection).
    """

    def __init__(self, app: ASGIApp, metrics: Metrics, alerts: ErrorAlerts) -> None:
        self.app = app
        self.metrics = metrics
        self.alerts = alerts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        rid = incoming if _VALID_ID.match(incoming) else new_request_id()
        token = request_id_ctx.set(rid)
        structlog.contextvars.bind_contextvars(request_id=rid)
        start = time.perf_counter()
        status = 500
        started = False
        failure: Exception | None = None
        cut_off = False

        async def send_with_id(message: Message) -> None:
            nonlocal status, started
            if message["type"] == "http.response.start":
                started = True
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = rid
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception as exc:
            log.error("unhandled_exception", exc_info=exc)
            failure = exc
            cut_off = started  # too late for an error response
            if not cut_off:
                from app.core.errors import internal_error_response

                await internal_error_response()(scope, receive, send_with_id)
        finally:
            seconds = time.perf_counter() - start
            route = route_template(scope)
            self.metrics.observe(scope["method"], route, status, seconds)
            user_id = scope.get("state", {}).get("user_id")  # set by get_current_user
            log.info(
                "request",
                method=scope["method"],
                path=scope["path"],
                route=route,
                status=status,
                duration_ms=round(seconds * 1000, 2),
                user_id=str(user_id) if user_id else None,
            )
            structlog.contextvars.unbind_contextvars("request_id")
            request_id_ctx.reset(token)
        if failure is not None:
            await self.alerts.unexpected_error(scope, failure, rid)
            if cut_off:
                raise failure
