"""The signed-in user's inbox and preferences, always the caller's own, and the
admin tools (spec D§10)."""

import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import AfterValidator, StringConstraints

from app.contracts.notifications import Channel
from app.core.deps import AdminUser, CurrentUser, SessionDep, idempotency_header
from app.core.error_catalog import documents
from app.core.errors import NotFoundError, UnprocessableError
from app.core.pagination import (
    AdminPage,
    AdminPageInfo,
    Page,
    PageInfo,
    PageParamsDep,
    encode_cursor,
    id_from_cursor,
)
from app.core.schemas import reject_nul
from app.modules.notifications.admin import DeliveryFilters, NotificationAdminService
from app.modules.notifications.models import DeliveryStatus
from app.modules.notifications.preferences import LOCKED, can_set_email, effective
from app.modules.notifications.repository import (
    InboxRepository,
    PreferenceRepository,
    make_cursor,
    read_cursor,
)
from app.modules.notifications.schemas import (
    AdminDeliveryOut,
    AdminNotificationOut,
    DirectDeliveryOut,
    DirectNotification,
    DirectNotificationOut,
    NotificationOut,
    PreferenceOut,
    Preferences,
    PreferencesUpdate,
    UnreadCount,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])
admin_router = APIRouter(prefix="/admin/notifications", tags=["admin: notifications"])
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


# --- admin ---------------------------------------------------------------------

_Word = Annotated[str, StringConstraints(max_length=200), AfterValidator(reject_nul)]
_DirectKey = Annotated[
    str | None,
    idempotency_header(
        "A unique value per notification, such as a UUID. Sending the same request again with "
        "the same key returns the first notification instead of a second one."
    ),
]


def _admin_service(request: Request, session: SessionDep) -> NotificationAdminService:
    return NotificationAdminService(session, request.app.state.notification_audit)


_AdminService = Annotated[NotificationAdminService, Depends(_admin_service)]


@admin_router.get("", response_model=AdminPage[AdminDeliveryOut])
async def list_deliveries(
    _: AdminUser,
    service: _AdminService,
    page: PageParamsDep,
    status: Annotated[
        DeliveryStatus | None, Query(description="`dead` ones need attention.")
    ] = None,
    channel: Channel | None = None,
    type: Annotated[_Word | None, Query(description='For example "booking_accepted".')] = None,  # noqa: A002
    recipient_id: Annotated[_Word | None, Query(description="A user's id.")] = None,
    date_from: Annotated[dt.date | None, Query(description="First day included, in UTC.")] = None,
    date_to: Annotated[dt.date | None, Query(description="Last day included, in UTC.")] = None,
) -> AdminPage[AdminDeliveryOut]:
    """Every delivery of every notification, newest first."""
    filters = DeliveryFilters(status, channel, type, recipient_id, date_from, date_to)
    rows = await service.list_page(filters, page.limit, id_from_cursor(page.cursor))
    items = rows[: page.limit]
    more = len(rows) > page.limit
    return AdminPage[AdminDeliveryOut](
        items=[AdminDeliveryOut.build(*row) for row in items],
        page=AdminPageInfo(
            limit=page.limit,
            next_cursor=encode_cursor({"id": str(items[-1][0].id)}) if more else None,
            total=await service.count(filters),
        ),
    )


@admin_router.post(
    "",
    responses=documents(
        "NOT_FOUND", "IDEMPOTENCY_CONFLICT", "TEMPLATE_DATA_INVALID", "UNKNOWN_TEMPLATE"
    ),
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DirectNotificationOut,
)
async def send_notification(
    body: DirectNotification,
    admin: AdminUser,
    service: _AdminService,
    session: SessionDep,
    request: Request,
    idempotency_key: _DirectKey = None,
) -> DirectNotificationOut:
    """Send one person a notification of any type. Their preferences and the daily limit still
    apply, so an email can come back as `skipped`."""
    ingest = request.app.state.notification_service(session)
    result = await service.send(ingest, body, admin.id, idempotency_key, request)
    return DirectNotificationOut(
        id=result.notification_id,
        deliveries=[DirectDeliveryOut(channel=c, status=s) for c, s in result.deliveries],
    )


@admin_router.get("/{notification_id}", response_model=AdminNotificationOut)
async def get_notification(
    notification_id: uuid.UUID, _: AdminUser, service: _AdminService
) -> AdminNotificationOut:
    """One notification with its deliveries and every attempt."""
    return await service.detail(notification_id)


@admin_router.post(
    "/{notification_id}/retry",
    responses=documents("NOTHING_TO_RETRY"),
    response_model=AdminNotificationOut,
)
async def retry_notification(
    notification_id: uuid.UUID, admin: AdminUser, service: _AdminService, request: Request
) -> AdminNotificationOut:
    """Queue its failed and dead emails again, from the start."""
    return await service.retry(notification_id, admin.id, request)
