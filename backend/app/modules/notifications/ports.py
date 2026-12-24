"""What the notification service needs from its host, which implements it."""

import uuid
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.contracts.notifications import RecipientContact


class RecipientDirectory(Protocol):
    async def resolve(self, session: AsyncSession, recipient_id: str) -> RecipientContact | None:
        """The person's contact details, or None when they cannot be notified (unknown, or
        an account that is suspended)."""
        ...

    async def limits_emails_of(self, session: AsyncSession, actor_id: uuid.UUID) -> bool:
        """Whether the emails that this person's actions cause are limited per day."""
        ...


class AuditRecorder(Protocol):
    async def __call__(self, session: AsyncSession, entry: AuditEntry) -> object:
        """Add what an admin did to the host's audit log, in the caller's transaction."""
        ...
