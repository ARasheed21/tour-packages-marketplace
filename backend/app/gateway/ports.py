"""What the app plugs into the gateway (GW§5). The gateway never sees the app's models."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from starlette.requests import Request

# Who is calling, for limits and idempotency, without a database read: a user id from a valid
# access token, or None. G2 replaces it with the full Principal.
PrincipalKey = Callable[[Request], str | None]


@dataclass(frozen=True)
class UserFacts:
    """What the gateway may know about a user (G2)."""

    id: UUID
    role: str
    status: str
    token_version: int
    approved: bool | None = None


class PrincipalLoader(Protocol):  # G2
    async def load_user(self, subject: UUID, session_id: UUID | None) -> UserFacts | None: ...


class ApiKeyStore(Protocol):  # G2
    async def find(self, prefix: str) -> object | None: ...


class BlockListSource(Protocol):
    async def networks(self) -> Sequence[str]:
        """Every network blocked now, as CIDR text."""
        ...

    async def add_temporary(self, network: str, reason: str, until: datetime) -> None:
        """Block a network until a time, as the system (automatic blocks)."""
        ...


class HumanCheck(Protocol):  # G3
    async def verify(self, token: str, address: str | None) -> bool: ...
