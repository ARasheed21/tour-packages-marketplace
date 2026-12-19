import json
import uuid
from typing import Any

import structlog
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import ADMIN_NOTE_ACTIONS, REDACTED, AuditEntry
from app.core.audit_context import NO_CONTEXT, audit_context_ctx
from app.core.config import get_settings
from app.core.request_id import request_id_ctx
from app.modules.audit.models import AuditEvent

log = structlog.get_logger()

# Characters of JSON, not bytes: an Arabic text may be as long as an English one.
MAX_ENTRY_SIZE = 8192


def _size(entry: AuditEntry) -> int:
    return len(json.dumps(entry.model_dump(mode="json"), ensure_ascii=False))


def _within_limit(entry: AuditEntry) -> AuditEntry:
    """Refuse an entry that is too large, or in production keep only its field names: auditing
    must never break what is being audited."""
    size = _size(entry)
    if size <= MAX_ENTRY_SIZE:
        return entry
    if get_settings().environment != "production":
        raise ValueError(f"The audit entry {entry.action} is too large ({size} characters).")
    log.error("audit_entry_too_large", action=entry.action, size=size)
    return entry.model_copy(
        update={
            "changes": entry.changes and {field: [REDACTED, REDACTED] for field in entry.changes},
            "metadata": entry.metadata and dict.fromkeys(entry.metadata, REDACTED),
        }
    )


async def record(session: AsyncSession, entry: AuditEntry) -> AuditEvent:
    """Add an entry to the caller's transaction, before the commit. The caller commits."""
    entry = _within_limit(entry)
    # What the system does inside a request (the scheduled tick) is not the caller's doing.
    context = NO_CONTEXT if entry.actor_type == "system" else audit_context_ctx.get()
    event = AuditEvent(
        actor_id=entry.actor_id,
        actor_type=entry.actor_type,
        action=entry.action,
        entity_type=entry.entity_type,
        entity_id=entry.entity_id,
        changes=entry.changes,
        reason=entry.reason,
        note=entry.note,
        metadata_=entry.metadata,
        source=get_settings().audit_source,
        ip_address=context.ip,
        user_agent=context.user_agent,
        request_id=request_id_ctx.get(),
    )
    session.add(event)
    await session.flush()
    return event


async def record_audit(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    metadata: dict[str, Any] | None = None,
    request: Request | None = None,
) -> AuditEvent:
    """The old way to write an entry, until every caller builds its own."""
    rest = dict(metadata or {})
    changes: dict[str, Any] = rest.pop("changes", {})
    if "to" in rest:
        changes["status"] = [rest.pop("from", None), rest.pop("to")]
    changes |= {field: [REDACTED, REDACTED] for field in rest.pop("fields", [])}
    if rename := rest.pop("business_name", None):
        changes["business_name"] = [rename["from"], rename["to"]]
    reason = rest.pop("reason", None)
    typed = action in ADMIN_NOTE_ACTIONS
    entry = AuditEntry(
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=actor_id,
        actor_type="user" if actor_id else "system",
        changes=changes or None,
        reason=None if typed else reason,
        note=reason if typed else None,
        metadata=rest or None,
    )
    return await record(session, entry)
