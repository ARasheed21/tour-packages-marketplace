"""In-memory rate limiting (single instance). Swap the storage for Redis when scaling out."""

import ipaddress
import math
import time
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request
from limits import RateLimitItem, parse
from limits.storage import MemoryStorage
from limits.strategies import FixedWindowRateLimiter

from app.core.errors import AppError

LOGIN = parse("5/minute")  # per IP + email
LOGIN_PER_EMAIL = parse("10/minute")  # per email, any IP
LOGIN_PER_IP = parse("30/minute")  # any email, also when the body is invalid
REGISTER = parse("5/minute")
FORGOT_PASSWORD = parse("3/minute")
FORGOT_PASSWORD_PER_EMAIL = parse("5/hour")  # any IP; going over it is not reported
RESET_PASSWORD = parse("10/minute")
REFRESH = parse("30/minute")
BOOKING_CREATE = parse("10/minute")  # per user
PROBLEM_REPORT = parse("5/hour")  # per traveler: each one asks an admin to look
IMAGE_UPLOAD = parse("20/minute")  # per user
MEDIA_UPLOAD = parse("30/minute")  # per user, starting an upload
ANNOUNCEMENT = parse("10/hour")  # per admin
AUDIT_VERIFY = parse("30/minute")  # per admin; one call checks up to 5000 entries
TICK = parse("6/minute")  # the scheduled jobs, for everyone together
SEARCH = parse("120/minute")  # generous: a household or an office can share one address


class RateLimitedError(AppError):
    def __init__(self, retry_after: int) -> None:
        super().__init__("RATE_LIMITED", "Too many requests. Please try again later.", 429)
        self.retry_after = retry_after


class RateLimiter:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self._limiter = FixedWindowRateLimiter(MemoryStorage())

    def hit(self, item: RateLimitItem, *identifiers: str) -> None:
        """Count one request; raise RateLimitedError when the limit is exceeded."""
        if not self.enabled:
            return
        if not self._limiter.hit(item, *identifiers):
            reset_at, _ = self._limiter.get_window_stats(item, *identifiers)
            raise RateLimitedError(max(1, math.ceil(reset_at - time.time())))


def client_ip(request: Request) -> str:
    """Who a limit counts. The audit log keeps the full address."""
    host = request.client.host if request.client else "unknown"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if isinstance(address, ipaddress.IPv4Address):
        return str(address)
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    # One home or phone gets a whole /64 and could use a new address for every request.
    return str(ipaddress.IPv6Network((address, 64), strict=False))


def get_rate_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.rate_limiter
    return limiter


RateLimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]


def limit_per_ip(item: RateLimitItem, name: str) -> Callable[..., Awaitable[None]]:
    """A route dependency. Dependencies run before the body is validated, so requests
    with missing or wrong fields count too. Only a body that is not JSON at all does not."""

    async def _limit(request: Request, limiter: RateLimiterDep) -> None:
        limiter.hit(item, name, client_ip(request))

    return _limit
