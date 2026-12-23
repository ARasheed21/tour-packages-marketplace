"""Everything the gateway can be told, with safe defaults. The app builds it from its settings."""

from dataclasses import dataclass, field
from typing import Literal

OriginLockMode = Literal["off", "report", "enforce"]

ALWAYS_OPEN = ("/health", "/ready", "/metrics")


@dataclass(frozen=True)
class DefaultLimits:
    """Limits every API route has, on top of its own (GW§6.7)."""

    anonymous: str = "300/minute"  # per address
    signed_in: str = "600/minute"  # per principal
    writes: str = "120/minute"  # per principal (or address), POST/PUT/PATCH/DELETE


@dataclass(frozen=True)
class GatewayConfig:
    # Paths below this are the API: default limits, no-store, origin lock, JSON 404s.
    api_prefix: str = "/api/"
    hosted: bool = False

    # Client address and edge trust (GW§6.2).
    edge_secrets: tuple[str, ...] = ()  # current first; any of them is accepted
    client_ip_header: str | None = None  # the hosting proxy's header, when it always sets it
    allowed_hosts: tuple[str, ...] = ()  # empty: any Host header

    # Direct calls that skip the edge (GW§6.3).
    origin_lock: OriginLockMode = "off"
    origin_exempt: tuple[str, ...] = (*ALWAYS_OPEN, "/internal/", "/docs", "/openapi.json")

    # Headers and CORS (GW§6.5).
    cors_origins: tuple[str, ...] = ()
    cors_methods: tuple[str, ...] = ("GET", "POST", "PATCH", "PUT", "DELETE")
    cors_headers: tuple[str, ...] = (
        "Authorization",
        "Content-Type",
        "X-Request-ID",
        "Idempotency-Key",
        "X-Human-Check",
    )
    cors_expose: tuple[str, ...] = (
        "X-Request-ID",
        "Retry-After",
        "RateLimit",
        "RateLimit-Policy",
        "Idempotent-Replayed",
    )
    # Pages that load scripts and styles, so they keep their own policy.
    csp_exempt: tuple[str, ...] = ("/docs", "/redoc")

    # Request shape (GW§6.5).
    max_body_bytes: int = 1_048_576
    body_limits: tuple[tuple[str, int], ...] = ()  # (path regex, bytes); the first match counts
    # Generous: filters send long values (a 20 KB number is valid, if odd); uvicorn has its own
    # cap on the request line.
    max_url_bytes: int = 32_768
    max_query_params: int = 50
    max_header_bytes: int = 16_384
    methods: frozenset[str] = frozenset(
        {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
    )

    # Load and time (GW§6.6).
    max_in_flight: int = 64
    max_in_flight_per_client: int = 16  # one address: a page loads about ten things at once
    # Not checked against the block list: machines that must always get through. They have
    # their own proof, such as a signature.
    block_exempt: tuple[str, ...] = ()
    shed_exempt: tuple[str, ...] = ALWAYS_OPEN
    request_budget_seconds: float = 15.0

    # Rate limits (GW§6.7).
    default_limits: DefaultLimits = field(default_factory=DefaultLimits)
    auto_block_threshold: int = 20  # rate-limited auth requests per address per hour
    auto_block_seconds: int = 3600

    # Block list (GW§6.4).
    block_cache_seconds: float = 60.0
