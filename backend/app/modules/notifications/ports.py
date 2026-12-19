"""What the notification service needs from its host, which implements it."""

import uuid
from typing import Any, Protocol

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.notifications import RecipientContact


class RecipientDirectory(Protocol):
    async def resolve(self, session: AsyncSession, recipient_id: str) -> RecipientContact | None:
        """The person's contact details, or None when they cannot be notified (unknown, or
        an account that is suspended)."""
        ...


class AuditRecorder(Protocol):
    async def __call__(
        self,
        session: AsyncSession,
        *,
        actor_id: uuid.UUID | None,
        action: str,
        entity_type: str,
        entity_id: uuid.UUID | None,
        metadata: dict[str, Any] | None = None,
        request: Request | None = None,
    ) -> object:
        """Add what an admin did to the host's audit log, in the caller's transaction."""
        ...
