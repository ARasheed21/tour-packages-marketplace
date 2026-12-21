import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response, status

from app.core.deps import AdminUser, CurrentUser, SessionDep
from app.core.error_catalog import documents
from app.core.pagination import AdminPage, AdminPageInfo, PageParamsDep
from app.core.schemas import SearchText
from app.modules.auth.sessions import SessionService
from app.modules.users.admin import UserAdminService, UserFilters
from app.modules.users.models import UserRole, UserStatus
from app.modules.users.schemas import UpdateMeRequest, UserOut, UserStatusUpdate
from app.modules.users.service import UserService

router = APIRouter(prefix="/me", tags=["me"])
admin_router = APIRouter(prefix="/admin/users", tags=["admin: users"])


@router.get("", response_model=UserOut)
async def get_me(user: CurrentUser) -> UserOut:
    return UserOut.from_user(user)


@router.patch("", response_model=UserOut)
async def update_me(body: UpdateMeRequest, user: CurrentUser, session: SessionDep) -> UserOut:
    updated = await UserService(session).update_me(user, body)
    return UserOut.from_user(updated)


# --- admin ---------------------------------------------------------------------

Search = Annotated[SearchText | None, Query(description="Matches part of the name or email.")]


@admin_router.get("", response_model=AdminPage[UserOut])
async def list_users(
    _: AdminUser,
    session: SessionDep,
    page: PageParamsDep,
    role: UserRole | None = None,
    status: UserStatus | None = None,
    q: Search = None,
) -> AdminPage[UserOut]:
    filters = UserFilters(role=role, status=status, q=q)
    rows, next_cursor, total = await UserAdminService(session).list_page(filters, page)
    return AdminPage[UserOut](
        items=[UserOut.from_user(u) for u in rows],
        page=AdminPageInfo(limit=page.limit, next_cursor=next_cursor, total=total),
    )


@admin_router.get("/{user_id}", response_model=UserOut)
async def get_user(user_id: uuid.UUID, _: AdminUser, session: SessionDep) -> UserOut:
    return UserOut.from_user(await UserAdminService(session).get(user_id))


@admin_router.patch(
    "/{user_id}/status",
    responses=documents("CANNOT_CHANGE_OWN_STATUS", "INVALID_STATE_TRANSITION"),
    response_model=UserOut,
)
async def set_user_status(
    user_id: uuid.UUID,
    body: UserStatusUpdate,
    admin: AdminUser,
    session: SessionDep,
    request: Request,
) -> UserOut:
    """Suspending ends every session of the account at once. An approved provider's tours go
    offline, and requests still waiting for an answer are closed. Whoever waited for the
    suspended person is notified."""
    user = await UserAdminService(session).set_status(
        user_id, body.status, body.reason, admin, request
    )
    return UserOut.from_user(user)


@admin_router.post("/{user_id}/end-sessions", status_code=status.HTTP_204_NO_CONTENT)
async def end_user_sessions(user_id: uuid.UUID, admin: AdminUser, session: SessionDep) -> Response:
    """Sign the account out on every device at once, without suspending it (for example after
    a lost phone). Their access tokens stop working at the next request."""
    await SessionService(session).end_all(user_id, admin)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
