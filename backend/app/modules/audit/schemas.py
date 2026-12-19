import uuid
from datetime import datetime
from typing import Annotated, Any, Self, cast

from pydantic import Field

from app.contracts.audit import ActorType
from app.core.schemas import ResponseModel
from app.modules.audit.models import AuditEvent


class AuditActorOut(ResponseModel):
    id: uuid.UUID
    name: str | None
    email: str | None


class AuditEventOut(ResponseModel):
    id: uuid.UUID
    seq: Annotated[int, Field(description="The entry's number, in the order entries were written.")]
    actor: Annotated[
        AuditActorOut | None,
        Field(description="Null when the system did it, such as closing an unanswered request."),
    ]
    actor_type: ActorType
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    changes: Annotated[
        dict[str, list[Any]] | None,
        Field(
            description='Each changed field as [old, new]. "[hidden]" stands for both when '
            "they are personal."
        ),
    ]
    reason: Annotated[str | None, Field(description='A code, such as "no_answer".')]
    note: Annotated[str | None, Field(description="The reason an admin typed.")]
    metadata: dict[str, Any] | None
    source: Annotated[str, Field(description="The application that wrote the entry.")]
    ip_address: str | None
    request_id: str | None
    created_at: datetime

    @classmethod
    def build(cls, event: AuditEvent, actors: dict[uuid.UUID, tuple[str, str | None]]) -> Self:
        actor = None
        if event.actor_id is not None:
            name, email = actors.get(event.actor_id, (None, None))
            actor = AuditActorOut(id=event.actor_id, name=name, email=email)
        return cls(
            id=event.id,
            seq=event.seq,
            actor=actor,
            actor_type=cast(ActorType, event.actor_type),
            action=event.action,
            entity_type=event.entity_type,
            entity_id=event.entity_id,
            changes=event.changes,
            reason=event.reason,
            note=event.note,
            metadata=event.metadata_,
            source=event.source,
            ip_address=str(event.ip_address) if event.ip_address else None,
            request_id=event.request_id,
            created_at=event.created_at,
        )


class AuditVerifyOut(ResponseModel):
    ok: Annotated[bool, Field(description="False when an entry doesn't match its seal.")]
    checked: Annotated[int, Field(description="How many sealed entries this call checked.")]
    first_bad_seq: Annotated[
        int | None,
        Field(description="The first entry that doesn't match: changed, or after a removed one."),
    ]
    next_from_seq: Annotated[
        int | None,
        Field(description="Call again with this `from_seq` to go on. Null when the check is done."),
    ]
    head_seq: Annotated[
        int, Field(description="The last sealed entry. Newer ones aren't sealed yet.")
    ]
