import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import count_rows
from app.modules.audit.models import AuditEvent
from app.modules.users.models import User


@dataclass(frozen=True)
class AuditFilters:
    actor_id: uuid.UUID | None = None
    action: str | None = None
    entity_type: str | None = None
    entity_id: uuid.UUID | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None


def _filtered(filters: AuditFilters) -> Select[AuditEvent]:
    stmt = select(AuditEvent)
    if filters.actor_id is not None:
        stmt = stmt.where(AuditEvent.actor_id == filters.actor_id)
    if filters.action is not None:
        stmt = stmt.where(AuditEvent.action == filters.action)
    if filters.entity_type is not None:
        stmt = stmt.where(AuditEvent.entity_type == filters.entity_type)
    if filters.entity_id is not None:
        stmt = stmt.where(AuditEvent.entity_id == filters.entity_id)
    if filters.created_from is not None:
        stmt = stmt.where(AuditEvent.created_at >= filters.created_from)
    if filters.created_to is not None:
        stmt = stmt.where(AuditEvent.created_at <= filters.created_to)
    return stmt


class AuditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def count(self, filters: AuditFilters) -> int:
        return await count_rows(self.session, _filtered(filters))

    async def list_page(
        self, filters: AuditFilters, limit: int, before_id: uuid.UUID | None
    ) -> list[AuditEvent]:
        """Newest first, keyset on id. Fetches limit + 1."""
        stmt = _filtered(filters).order_by(AuditEvent.id.desc()).limit(limit + 1)
        if before_id is not None:
            stmt = stmt.where(AuditEvent.id < before_id)
        return list((await self.session.execute(stmt)).scalars())

    async def actors(self, events: list[AuditEvent]) -> dict[uuid.UUID, tuple[str, str]]:
        """Name and email of everyone who acted. An audit event may outlive its actor."""
        ids = {e.actor_id for e in events if e.actor_id}
        stmt = select(User.id, User.name, User.email).where(User.id.in_(ids))
        return {row.id: (row.name, row.email) for row in await self.session.execute(stmt)}
