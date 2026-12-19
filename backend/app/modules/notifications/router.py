"""The signed-in user's inbox and preferences (spec D§10). Always the caller's own."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.deps import CurrentUser, SessionDep
from app.core.error_catalog import documents
from app.core.errors import NotFoundError, UnprocessableError
from app.core.pagination import Page, PageInfo, PageParamsDep
from app.modules.notifications.preferences import LOCKED, can_set_email, effective
from app.modules.notifications.repository import (
    InboxRepository,
    PreferenceRepository,
    make_cursor,
    read_cursor,
)
from app.modules.notifications.schemas import (
    NotificationOut,
    PreferenceOut,
    Preferences,
    PreferencesUpdate,
    UnreadCount,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])
preferences_router = APIRouter(prefix="/me/notification-preferences", tags=["notifications"])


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


# --- preferences ---------------------------------------------------------------


async def _preferences(repo: PreferenceRepository, recipient_id: str) -> Preferences:
    stored = await repo.email(recipient_id)
    return Preferences(
        items=[
            PreferenceOut(category=category, email=email, locked=locked)
            for category, email, locked in effective(stored)
        ]
    )


@preferences_router.get("", response_model=Preferences)
async def get_preferences(user: CurrentUser, session: SessionDep) -> Preferences:
    """Which categories the caller also gets by email."""
    return await _preferences(PreferenceRepository(session), str(user.id))


@preferences_router.put("", responses=documents("PREFERENCE_LOCKED"), response_model=Preferences)
async def update_preferences(
    body: PreferencesUpdate, user: CurrentUser, session: SessionDep
) -> Preferences:
    """Turn emails on or off per category. Answers with the whole new list."""
    for item in body.items:
        if not can_set_email(item.category, item.email):
            raise UnprocessableError(
                "PREFERENCE_LOCKED",
                "Emails of this category cannot be changed.",
                {"category": item.category.value},
            )
    repo = PreferenceRepository(session)
    choices = {i.category: i.email for i in body.items if i.category not in LOCKED}
    await repo.set_email(str(user.id), choices)
    await session.commit()
    return await _preferences(repo, str(user.id))
