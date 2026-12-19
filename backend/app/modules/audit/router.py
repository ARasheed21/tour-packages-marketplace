import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AfterValidator, AwareDatetime, StringConstraints

from app.contracts.audit import ActorType
from app.core.deps import AdminUser, SessionDep
from app.core.pagination import AdminPage, AdminPageInfo, PageParamsDep, id_from_cursor, split_page
from app.core.schemas import reject_nul
from app.modules.audit.ports import ActorDirectory
from app.modules.audit.repository import AuditFilters, AuditRepository
from app.modules.audit.schemas import AuditEventOut

admin_router = APIRouter(prefix="/admin/audit-events", tags=["admin: audit log"])

_Word = Annotated[str, StringConstraints(max_length=80), AfterValidator(reject_nul)]


def _in_utc(value: datetime) -> datetime:
    try:
        return value.astimezone(UTC)
    except OverflowError:
        raise ValueError("The time is out of range.") from None


_Time = Annotated[AwareDatetime, AfterValidator(_in_utc)]


def _actor_directory(request: Request) -> ActorDirectory:
    directory: ActorDirectory = request.app.state.audit_actors
    return directory


@admin_router.get("", response_model=AdminPage[AuditEventOut])
async def list_audit_events(
    _: AdminUser,
    session: SessionDep,
    page: PageParamsDep,
    directory: Annotated[ActorDirectory, Depends(_actor_directory)],
    actor_id: uuid.UUID | None = None,
    actor_type: Annotated[
        ActorType | None, Query(description='"system" is what the platform did by itself.')
    ] = None,
    action: Annotated[_Word | None, Query(description='For example "tour.approved".')] = None,
    entity_type: Annotated[_Word | None, Query(description='For example "tour".')] = None,
    entity_id: uuid.UUID | None = None,
    created_from: _Time | None = None,
    created_to: _Time | None = None,
) -> AdminPage[AuditEventOut]:
    """Who changed what, newest first."""
    filters = AuditFilters(
        actor_id, actor_type, action, entity_type, entity_id, created_from, created_to
    )
    repo = AuditRepository(session)
    rows = await repo.list_page(filters, page.limit, id_from_cursor(page.cursor))
    items, next_cursor = split_page(rows, page.limit)
    actors = await directory.names(session, {e.actor_id for e in items if e.actor_id})
    total = await repo.count(filters)
    return AdminPage[AuditEventOut](
        items=[AuditEventOut.build(e, actors) for e in items],
        page=AdminPageInfo(limit=page.limit, next_cursor=next_cursor, total=total),
    )
