"""What the gateway keeps on `app.state.gateway` while the app runs."""

from dataclasses import dataclass, field
from typing import Any

from starlette.requests import Request

from app.gateway.config import GatewayConfig
from app.gateway.metrics import GatewayMetrics
from app.gateway.ports import HumanCheck, PrincipalKey
from app.gateway.protect import AutoBlocker, BlockList


def _nobody(_: Request) -> str | None:
    return None


@dataclass
class Gateway:
    config: GatewayConfig
    metrics: GatewayMetrics
    blocks: BlockList
    auto_blocker: AutoBlocker
    principal_key: PrincipalKey = _nobody
    idempotency: Any = None  # an IdempotencyStore, when the app has one
    authenticator: Any = None  # an identity.Authenticator, when the app has one
    human: HumanCheck | None = None  # None: the bot check is off
    failures: Any = None  # human.RecentFailures: failed sign-ins per address
    extras: dict[str, Any] = field(default_factory=dict)


def gateway_of(request: Request) -> Gateway | None:
    found: Gateway | None = getattr(request.app.state, "gateway", None)
    return found
