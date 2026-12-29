"""A reusable API gateway inside a FastAPI app (docs/gateway/README.md).

It imports nothing from the app around it: the app plugs in through `ports` and builds a
`GatewayConfig` from its own settings. tests/contract/test_boundaries.py keeps it that way."""

from app.gateway.client import ClientAddress, client_ip, network_of
from app.gateway.config import DefaultLimits, GatewayConfig
from app.gateway.context import RequestContext, new_request_id, route_template
from app.gateway.errors import GatewayError, error_body, error_response
from app.gateway.human import (
    HumanCheckFailed,
    Turnstile,
    human_check,
    human_check_after_failures,
    note_failure,
)
from app.gateway.idempotency import IdempotencyStore, SqlIdempotencyStore, idempotent
from app.gateway.identity import (
    Authenticator,
    KeyRing,
    Principal,
    authenticate,
    require,
)
from app.gateway.install import GatewayPorts, install_gateway, middleware_order
from app.gateway.metrics import GatewayMetrics
from app.gateway.outbound import (
    CircuitBreaker,
    ResilientClient,
    RetryPolicy,
    UpstreamTimeout,
    UpstreamUnavailable,
)
from app.gateway.ports import BlockListSource, HumanCheck, PrincipalKey
from app.gateway.ratelimit import (
    Key,
    MemoryStore,
    PostgresStore,
    RateLimitedError,
    RateLimiter,
    RateLimiterDep,
    RatePolicy,
    default_limits,
    limit_per_ip,
    rate_limit,
)
from app.gateway.routes import budget, cache_public, no_store
from app.gateway.runtime import Gateway, gateway_of
from app.gateway.state import remaining_budget, request_id_ctx
from app.gateway.tracing import native_telemetry_off
from app.gateway.versions import ApiVersion, deprecated, version_marker

__all__ = [
    "native_telemetry_off",
    "ApiVersion",
    "Authenticator",
    "KeyRing",
    "Principal",
    "authenticate",
    "require",
    "BlockListSource",
    "CircuitBreaker",
    "ClientAddress",
    "DefaultLimits",
    "Gateway",
    "GatewayConfig",
    "GatewayError",
    "GatewayMetrics",
    "GatewayPorts",
    "HumanCheck",
    "HumanCheckFailed",
    "IdempotencyStore",
    "Key",
    "MemoryStore",
    "PostgresStore",
    "PrincipalKey",
    "RateLimitedError",
    "RateLimiter",
    "RateLimiterDep",
    "RatePolicy",
    "RequestContext",
    "ResilientClient",
    "RetryPolicy",
    "SqlIdempotencyStore",
    "Turnstile",
    "UpstreamTimeout",
    "UpstreamUnavailable",
    "budget",
    "cache_public",
    "client_ip",
    "default_limits",
    "deprecated",
    "error_body",
    "error_response",
    "gateway_of",
    "human_check",
    "human_check_after_failures",
    "idempotent",
    "install_gateway",
    "limit_per_ip",
    "middleware_order",
    "network_of",
    "new_request_id",
    "no_store",
    "note_failure",
    "rate_limit",
    "remaining_budget",
    "request_id_ctx",
    "route_template",
    "version_marker",
]
