"""Who is calling (GW§7.1): a person, a machine with an API key, or the app itself."""

from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

PrincipalKind = Literal["user", "api_key", "service"]
AuthMethod = Literal["password", "google", "api_key", "token"]


@dataclass(frozen=True)
class Principal:
    kind: PrincipalKind
    id: UUID
    role: str | None = None  # users only; roles are the app's business
    scopes: frozenset[str] = field(default_factory=frozenset)  # API keys and services
    session_id: UUID | None = None  # users only
    auth_method: AuthMethod = "token"

    @property
    def key(self) -> str:
        """How limits and idempotency records tell callers apart."""
        return f"{self.kind}:{self.id}" if self.kind != "user" else str(self.id)
