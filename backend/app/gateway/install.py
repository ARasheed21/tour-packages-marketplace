"""`install_gateway(app, config, ports)`: the whole pipeline in the right order (GW§5)."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.gateway.client import ClientAddress, client_ip
from app.gateway.config import ALWAYS_OPEN, GatewayConfig
from app.gateway.context import OnError, RequestContext
from app.gateway.errors import GatewayError, error_response, gateway_error_handler
from app.gateway.human import RecentFailures
from app.gateway.idempotency import (
    IdempotencyCapture,
    IdempotencyStore,
    IdempotentReplay,
    replay_handler,
)
from app.gateway.identity.authenticate import Authenticator
from app.gateway.metrics import GatewayMetrics
from app.gateway.ports import BlockListSource, Counts, HumanCheck, PrincipalKey
from app.gateway.protect import (
    AutoBlocker,
    BlockList,
    BlockListGuard,
    Deadline,
    LoadShedder,
    OriginLock,
    RequestShape,
    SecurityHeaders,
)
from app.gateway.ratelimit import RateLimitedError, RateLimiter
from app.gateway.runtime import Gateway, gateway_of

# Outermost first. A test asserts the app gets exactly this order.
ORDER = (
    "RequestContext",
    "SecurityHeaders",
    "ClientAddress",
    "TrustedHostMiddleware",
    "CORSMiddleware",
    "OriginLock",
    "BlockListGuard",
    # the app's own steps that need the client's address (`after_client`) go here
    "RequestShape",
    "LoadShedder",
    "Deadline",
    "IdempotencyCapture",
)


@dataclass(frozen=True)
class GatewayPorts:
    principal_key: PrincipalKey | None = None
    block_source: BlockListSource | None = None
    idempotency: IdempotencyStore | None = None
    # Who is calling (G2). Also gives the limits their principal key when none is given.
    authenticator: Authenticator | None = None
    # Tells people from bots on forms (`human_check()`). None: the check is off.
    human: HumanCheck | None = None
    # Where failed sign-ins and refusals are counted. None: in this copy's memory.
    counts: Counts | None = None


async def _rate_limited(request: Request, exc: Exception) -> JSONResponse:
    """The envelope, after counting refusals of auth policies towards a temporary block."""
    assert isinstance(exc, RateLimitedError)
    gateway = gateway_of(request)
    if gateway is not None and exc.policy is not None and exc.policy.auto_block:
        await gateway.auto_blocker.limited(client_ip(request))
    return await gateway_error_handler(request, exc)


_HTTP_CODES = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    """Starlette's own errors (no route, wrong method) in the envelope, not as plain text."""
    assert isinstance(exc, StarletteHTTPException)
    code = _HTTP_CODES.get(exc.status_code, f"HTTP_{exc.status_code}")
    message = "Resource not found." if exc.status_code == 404 else str(exc.detail)
    headers = dict(exc.headers) if exc.headers else None
    return error_response(exc.status_code, code, message, headers=headers)


def install_gateway(
    app: FastAPI,
    config: GatewayConfig,
    ports: GatewayPorts | None = None,
    *,
    metrics: GatewayMetrics | None = None,
    on_error: OnError | None = None,
    raw_paths: Sequence[str] = (),
    after_client: Sequence[type[Any]] = (),
) -> Gateway:
    """Add the gateway's steps, error handlers and state to an app. Call it once, before the
    app serves anything. `raw_paths`: API path patterns whose bodies are not JSON (uploads).
    `after_client`: the app's own middleware classes that need the visitor's address."""
    ports = ports or GatewayPorts()
    metrics = metrics or GatewayMetrics()
    blocks = BlockList(ports.block_source, metrics, config.block_cache_seconds)
    counts = ports.counts or RateLimiter()
    gateway = Gateway(
        config=config,
        metrics=metrics,
        blocks=blocks,
        auto_blocker=AutoBlocker(
            blocks, counts, config.auto_block_threshold, config.auto_block_seconds
        ),
        idempotency=ports.idempotency,
        authenticator=ports.authenticator,
        human=ports.human,
        failures=RecentFailures(counts),
    )
    if ports.principal_key is not None:
        gateway.principal_key = ports.principal_key
    elif ports.authenticator is not None:
        gateway.principal_key = ports.authenticator.principal_key
    app.state.gateway = gateway

    app.add_exception_handler(GatewayError, gateway_error_handler)
    app.add_exception_handler(RateLimitedError, _rate_limited)
    app.add_exception_handler(IdempotentReplay, replay_handler)
    # FastAPI's default answers {"detail": ...}; an app's own handler stays.
    if app.exception_handlers.get(StarletteHTTPException) in (None, http_exception_handler):
        app.add_exception_handler(StarletteHTTPException, _http_error)

    # Starlette runs the last-added middleware first, so this list is added innermost first.
    app.add_middleware(IdempotencyCapture, metrics=metrics)
    app.add_middleware(Deadline, seconds=config.request_budget_seconds, metrics=metrics)
    app.add_middleware(
        LoadShedder,
        max_in_flight=config.max_in_flight,
        metrics=metrics,
        exempt=config.shed_exempt,
        max_per_client=config.max_in_flight_per_client,
    )
    app.add_middleware(
        RequestShape,
        limits=[(re.compile(p), n) for p, n in config.body_limits],
        max_body=config.max_body_bytes,
        raw_paths=[re.compile(p) for p in raw_paths],
        api_prefix=config.api_prefix,
        max_url=config.max_url_bytes,
        max_query_params=config.max_query_params,
        max_header_bytes=config.max_header_bytes,
        methods=config.methods,
        metrics=metrics,
    )
    for step in reversed(after_client):
        app.add_middleware(step)
    app.add_middleware(
        BlockListGuard,
        blocks=blocks,
        metrics=metrics,
        exempt=(*config.shed_exempt, *config.block_exempt),
    )
    app.add_middleware(
        OriginLock,
        mode=config.origin_lock,
        metrics=metrics,
        api_prefix=config.api_prefix,
        exempt=config.origin_exempt,
        accept=ports.authenticator.accepts_direct if ports.authenticator else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(config.cors_origins),
        allow_credentials=True,
        allow_methods=list(config.cors_methods),
        allow_headers=list(config.cors_headers),
        expose_headers=list(config.cors_expose),
    )
    if config.allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(config.allowed_hosts))
    app.add_middleware(
        ClientAddress, header=config.client_ip_header, proxy_secret=config.edge_secrets
    )
    app.add_middleware(
        SecurityHeaders,
        hsts=config.hosted,
        api_prefix=config.api_prefix,
        csp_exempt=config.csp_exempt,
    )
    app.add_middleware(RequestContext, metrics=metrics, on_error=on_error, untraced=ALWAYS_OPEN)
    return gateway


def middleware_order(app: FastAPI) -> list[str]:
    """The names of the app's middleware, outermost first."""
    return [m.cls.__name__ for m in app.user_middleware]  # type: ignore[attr-defined]
