import uuid
from datetime import datetime
from typing import Self

from app.core.outbox import OutboxEvent, OutboxStatus
from app.core.schemas import ResponseModel


class AdminEventOut(ResponseModel):
    """An outbox event without its payload, which holds people's personal data."""

    id: uuid.UUID
    type: str
    version: int
    status: OutboxStatus
    attempts: int
    last_error: str | None
    created_at: datetime
    processed_at: datetime | None
    actor_id: uuid.UUID | None

    @classmethod
    def build(cls, event: OutboxEvent) -> Self:
        actor = event.payload.get("actor_id")
        return cls(
            id=event.id,
            type=event.type,
            version=event.version,
            status=event.status,
            attempts=event.attempts,
            last_error=event.last_error,
            created_at=event.created_at,
            processed_at=event.processed_at,
            actor_id=uuid.UUID(actor) if actor else None,
        )
