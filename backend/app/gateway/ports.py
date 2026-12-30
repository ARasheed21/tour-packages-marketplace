"""What the app plugs into the gateway (GW§5). The gateway never sees the app's models."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from starlette.requests import Request

# Who is calling, for limits and idempotency, without a database read: a user id from a valid
# access token, an API key's prefix, or None.
PrincipalKey = Callable[[Request], str | None]


@dataclass(frozen=True)
class ApiKeyFacts:
    """What the gateway needs to accept a key. The store returns it by prefix."""

    id: UUID
    prefix: str
    key_hash: str
    scopes: frozenset[str]
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    rate_per_minute: int | None = None


@dataclass(frozen=True)
class UserFacts:
    """What the gateway may know about a user. `session_active` is None when the token named
    no session, else whether that session may still be used."""

    id: UUID
    role: str
    status: str
    token_version: int
    approved: bool | None = None
    session_active: bool | None = None
    session_method: str | None = None


class PrincipalLoader(Protocol):
    async def load_user(self, subject: UUID, session_id: UUID | None) -> UserFacts | None: ...


class ApiKeyStore(Protocol):
    async def find(self, prefix: str) -> ApiKeyFacts | None: ...

    async def touch(self, key_id: UUID, at: datetime) -> None:
        """Record that the key was used (called at most once a minute per key)."""
        ...


class BlockListSource(Protocol):
    async def networks(self) -> Sequence[str]:
        """Every network blocked now, as CIDR text."""
        ...

    async def add_temporary(self, network: str, reason: str, until: datetime) -> None:
        """Block a network until a time, as the system (automatic blocks)."""
        ...


class Counts(Protocol):
    """Counts over all copies of the app. A `RateLimiter` is one."""

    async def add(self, key: str, seconds: int) -> int:
        """Count one more, and return how many there are in this window of time."""
        ...

    async def count(self, key: str, seconds: int) -> int: ...


class HumanCheck(Protocol):
    async def verify(self, token: str, address: str | None) -> bool:
        """Whether the token shows a person. True when the service can't tell (fail open)."""
        ...
