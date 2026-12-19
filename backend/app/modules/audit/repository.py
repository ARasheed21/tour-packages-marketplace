import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import ActorType
from app.core.db import count_rows
from app.modules.audit.models import AuditEvent


@dataclass(frozen=True)
class AuditFilters:
    actor_id: uuid.UUID | None = None
    actor_type: ActorType | None = None
    action: str | None = None
    entity_type: str | None = None
    entity_id: uuid.UUID | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None


def _filtered(filters: AuditFilters) -> Select[AuditEvent]:
    stmt = select(AuditEvent)
    if filters.actor_id is not None:
        stmt = stmt.where(AuditEvent.actor_id == filters.actor_id)
    if filters.actor_type is not None:
        stmt = stmt.where(AuditEvent.actor_type == filters.actor_type)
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
