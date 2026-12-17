import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import AfterValidator, StringConstraints

from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.core.outbox import OutboxStatus
from app.core.pagination import AdminPage, AdminPageInfo, PageParamsDep, id_from_cursor, split_page
from app.core.schemas import reject_nul
from app.modules.events_admin.schemas import AdminEventOut
from app.modules.events_admin.service import EventsAdminService

admin_router = APIRouter(prefix="/admin/events", tags=["admin: events"])

_Word = Annotated[str, StringConstraints(max_length=80), AfterValidator(reject_nul)]


@admin_router.get("", response_model=AdminPage[AdminEventOut])
async def list_events(
    _: AdminUser,
    session: SessionDep,
    page: PageParamsDep,
    status: Annotated[
        OutboxStatus, Query(description="Dead events are the ones that need attention.")
    ] = OutboxStatus.dead,
    type: Annotated[_Word | None, Query(description='For example "BookingCreated".')] = None,  # noqa: A002
) -> AdminPage[AdminEventOut]:
    """Events in the outbox, newest first. The payload is never shown."""
    service = EventsAdminService(session)
    rows = await service.list_page(status, type, page.limit, id_from_cursor(page.cursor))
    items, next_cursor = split_page(rows, page.limit)
    return AdminPage[AdminEventOut](
        items=[AdminEventOut.build(e) for e in items],
        page=AdminPageInfo(
            limit=page.limit, next_cursor=next_cursor, total=await service.count(status, type)
        ),
    )


@admin_router.post(
    "/{event_id}/retry",
    responses=documents("INVALID_STATE_TRANSITION", "NOT_FOUND"),
    response_model=AdminEventOut,
)
async def retry_event(
    event_id: uuid.UUID, admin: AdminUser, session: SessionDep, request: Request
) -> AdminEventOut:
    """Queue a dead event again, from the start. Only dead events can be retried."""
    event = await EventsAdminService(session).retry(event_id, admin.id, request)
    return AdminEventOut.build(event)
