"""Is a person sending this form? (GW§8.8) A `HumanCheck` port, Cloudflare Turnstile as its
implementation, and a route dependency. When the service can't answer, the form goes through
(fail open): the rate limits still apply, and it is logged and counted."""

import uuid
from typing import Annotated, Any

import httpx
import structlog
from fastapi import Depends, Header, Request

from app.gateway.client import client_ip
from app.gateway.errors import GatewayError
from app.gateway.metrics import GatewayMetrics
from app.gateway.outbound import ResilientClient
from app.gateway.ports import Counts, HumanCheck
from app.gateway.runtime import gateway_of

log = structlog.get_logger("gateway")

SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
MAX_TOKEN = 2048  # Turnstile's own limit
# Answers that say something about us or the service, not about the visitor.
_NOT_THE_VISITOR = frozenset(
    {"missing-input-secret", "invalid-input-secret", "bad-request", "internal-error"}
)

HumanToken = Annotated[
    str | None,
    Header(
        alias="X-Human-Check",
        description="The Turnstile token of the form. Needed while the bot check is on.",
    ),
]


class HumanCheckFailed(GatewayError):
    def __init__(self) -> None:
        super().__init__(
            "HUMAN_CHECK_FAILED", "We could not confirm that a person sent this. Try again.", 403
        )


class Turnstile:
    def __init__(
        self, secret: str, client: ResilientClient, metrics: GatewayMetrics | None = None
    ) -> None:
        self._secret = secret
        self.client = client
        self.metrics = metrics

    async def verify(self, token: str, address: str | None) -> bool:
        if len(token) > MAX_TOKEN:
            return False
        data = {
            "secret": self._secret,
            "response": token,
            # A token counts once. With this, asking again after a lost answer is safe.
            "idempotency_key": str(uuid.uuid4()),
        }
        if address:
            data["remoteip"] = address
        try:
            answer = await self.client.post(SITEVERIFY, data=data, safe=True)
            body = answer.json()
            success, errors = body["success"], set(body.get("error-codes") or ())
        except (GatewayError, httpx.HTTPError, TimeoutError) as exc:
            return self._skipped(type(exc).__name__)
        except (ValueError, KeyError, TypeError, AttributeError):
            return self._skipped("unreadable_answer")
        if success is True:
            return True
        if ours := errors & _NOT_THE_VISITOR:
            return self._skipped(",".join(sorted(ours)))
        return False

    def _skipped(self, reason: str) -> bool:
        if self.metrics is not None:
            self.metrics.rejected("human_check_error")
        log.warning("human_check_skipped", reason=reason)
        return True


class RecentFailures:
    """Failed sign-ins per address within a window, over all copies of the app."""

    def __init__(self, counts: Counts, threshold: int = 3, window: int = 900) -> None:
        self.counts = counts
        self.threshold = threshold
        self.window = window

    async def add(self, address: str) -> None:
        await self.counts.add(f"failed-sign-in/{address}", self.window)

    async def suspicious(self, address: str) -> bool:
        failed = await self.counts.count(f"failed-sign-in/{address}", self.window)
        return failed >= self.threshold


async def check_human(request: Request, check: HumanCheck, token: str | None) -> None:
    """Raise HumanCheckFailed unless the token shows a person."""
    address = request.client.host if request.client else None
    if token and await check.verify(token, address):
        return
    gateway = gateway_of(request)
    if gateway is not None:
        gateway.metrics.rejected("human_check")
    raise HumanCheckFailed()


def human_check() -> Any:
    """A route dependency: the form must come with a token that shows a person. Does nothing
    while the app has no `HumanCheck`. List it after the route's rate limits."""

    async def _human(request: Request, x_human_check: HumanToken = None) -> None:
        gateway = gateway_of(request)
        if gateway is not None and gateway.human is not None:
            await check_human(request, gateway.human, x_human_check)

    return Depends(_human)


def human_check_after_failures() -> Any:
    """The same, but only for addresses with several recent failures (`note_failure`)."""

    async def _human(request: Request, x_human_check: HumanToken = None) -> None:
        gateway = gateway_of(request)
        if gateway is None or gateway.human is None:
            return
        if await gateway.failures.suspicious(client_ip(request)):
            await check_human(request, gateway.human, x_human_check)

    return Depends(_human)


async def note_failure(request: Request) -> None:
    gateway = gateway_of(request)
    if gateway is not None:
        await gateway.failures.add(client_ip(request))
