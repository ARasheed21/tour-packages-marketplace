"""The signed-in user's inbox (spec D§10). Always the caller's own notifications."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.deps import CurrentUser, SessionDep
from app.core.errors import NotFoundError
from app.core.pagination import Page, PageInfo, PageParamsDep
from app.modules.notifications.repository import InboxRepository, make_cursor, read_cursor
from app.modules.notifications.schemas import NotificationOut, UnreadCount

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=Page[NotificationOut])
async def list_notifications(
    user: CurrentUser,
    session: SessionDep,
    page: PageParamsDep,
    unread: Annotated[bool, Query(description="Only the ones not read yet.")] = False,
) -> Page[NotificationOut]:
    """The caller's notifications, newest first."""
    rows = await InboxRepository(session).page(
        str(user.id), unread=unread, limit=page.limit, after=read_cursor(page.cursor)
    )
    items = rows[: page.limit]
    more = len(rows) > page.limit
    return Page[NotificationOut](
        items=[NotificationOut.model_validate(n) for n in items],
        page=PageInfo(limit=page.limit, next_cursor=make_cursor(items[-1]) if more else None),
    )


@router.get("/unread-count", response_model=UnreadCount)
async def unread_count(user: CurrentUser, session: SessionDep) -> UnreadCount:
    return UnreadCount(count=await InboxRepository(session).unread_count(str(user.id)))


@router.post("/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_read(notification_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> None:
    """Mark one notification as read. Doing it again changes nothing."""
    if not await InboxRepository(session).mark_read(str(user.id), notification_id):
        raise NotFoundError("Notification not found.")
    await session.commit()


@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_read(user: CurrentUser, session: SessionDep) -> None:
    await InboxRepository(session).mark_all_read(str(user.id))
    await session.commit()
