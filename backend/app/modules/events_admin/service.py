import uuid

from fastapi import Request
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.clock import utc_now
from app.core.db import count_rows
from app.core.errors import ConflictError, NotFoundError
from app.core.outbox import OutboxEvent, OutboxStatus
from app.modules.audit.service import record


def _filtered(status: OutboxStatus, event_type: str | None) -> Select[OutboxEvent]:
    stmt = select(OutboxEvent).where(OutboxEvent.status == status)
    if event_type is not None:
        stmt = stmt.where(OutboxEvent.type == event_type)
    return stmt


class EventsAdminService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def count(self, status: OutboxStatus, event_type: str | None) -> int:
        return await count_rows(self.session, _filtered(status, event_type))

    async def list_page(
        self, status: OutboxStatus, event_type: str | None, limit: int, before_id: uuid.UUID | None
    ) -> list[OutboxEvent]:
        """Newest first, keyset on id (a UUIDv7, so id order is creation order)."""
        stmt = _filtered(status, event_type).order_by(OutboxEvent.id.desc()).limit(limit + 1)
        if before_id is not None:
            stmt = stmt.where(OutboxEvent.id < before_id)
        return list((await self.session.execute(stmt)).scalars())

    async def retry(
        self, event_id: uuid.UUID, admin_id: uuid.UUID, request: Request | None
    ) -> OutboxEvent:
        """Put a dead event back in the queue. Wakes the worker after the commit."""
        stmt = select(OutboxEvent).where(OutboxEvent.id == event_id).with_for_update()
        event = (await self.session.execute(stmt)).scalar_one_or_none()
        if event is None:
            raise NotFoundError("Event not found.")
        if event.status is not OutboxStatus.dead:
            raise ConflictError(
                "INVALID_STATE_TRANSITION",
                f"An event that is {event.status.value} cannot be retried.",
                {"from": event.status.value, "to": OutboxStatus.pending.value},
            )
        event.status = OutboxStatus.pending
        event.attempts = 0
        event.last_error = None
        event.available_at = utc_now()
        await record(
            self.session,
            AuditEntry(
                actor_id=admin_id,
                action="event.retried",
                entity_type="event",
                entity_id=event.id,
                metadata={"type": event.type},
            ),
        )
        # The same flag publish() sets: the commit below wakes the worker.
        self.session.info["published"] = True
        await self.session.commit()
        await self.session.refresh(event)
        return event
