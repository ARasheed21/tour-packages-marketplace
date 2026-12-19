"""What the notification service needs from its host, which implements it."""

from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.contracts.notifications import RecipientContact


class RecipientDirectory(Protocol):
    async def resolve(self, session: AsyncSession, recipient_id: str) -> RecipientContact | None:
        """The person's contact details, or None when they cannot be notified (unknown, or
        an account that is suspended)."""
        ...


class AuditRecorder(Protocol):
    async def __call__(self, session: AsyncSession, entry: AuditEntry) -> object:
        """Add what an admin did to the host's audit log, in the caller's transaction."""
        ...
