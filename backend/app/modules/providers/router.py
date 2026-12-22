import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.core.deps import AdminUser, ProviderUser, SessionDep
from app.core.error_catalog import documents
from app.core.pagination import AdminPage, AdminPageInfo, PageParamsDep
from app.core.schemas import SearchText
from app.modules.providers.repository import ProviderFilters
from app.modules.providers.schemas import (
    AdminProviderOut,
    OnlinePaymentsChange,
    ProviderProfileOut,
    ProviderProfileUpdate,
    RejectRequest,
)
from app.modules.providers.service import ProviderService
from app.modules.users.models import ApprovalStatus

provider_router = APIRouter(prefix="/provider", tags=["provider: profile"])
admin_router = APIRouter(prefix="/admin/providers", tags=["admin: providers"])


@provider_router.get("/profile", response_model=ProviderProfileOut)
async def get_profile(user: ProviderUser, session: SessionDep) -> ProviderProfileOut:
    return ProviderProfileOut.model_validate(ProviderService(session).get_own(user))


@provider_router.patch(
    "/profile", responses=documents("PROVIDER_SUSPENDED"), response_model=ProviderProfileOut
)
async def update_profile(
    body: ProviderProfileUpdate, user: ProviderUser, session: SessionDep, request: Request
) -> ProviderProfileOut:
    profile = await ProviderService(session).update_own(user, body, request)
    return ProviderProfileOut.model_validate(profile)


@provider_router.post(
    "/profile/resubmit",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=ProviderProfileOut,
)
async def resubmit_profile(
    user: ProviderUser, session: SessionDep, request: Request
) -> ProviderProfileOut:
    profile = await ProviderService(session).resubmit(user, request)
    return ProviderProfileOut.model_validate(profile)


@admin_router.get("", response_model=AdminPage[AdminProviderOut])
async def list_providers(
    _: AdminUser,
    session: SessionDep,
    page: PageParamsDep,
    approval_status: ApprovalStatus | None = None,
    q: Annotated[
        SearchText | None,
        Query(description="Matches part of the business name, or of the account's name or email."),
    ] = None,
) -> AdminPage[AdminProviderOut]:
    filters = ProviderFilters(status=approval_status, q=q)
    rows, next_cursor, total = await ProviderService(session).list_page(filters, page)
    return AdminPage[AdminProviderOut](
        items=[AdminProviderOut.model_validate(r) for r in rows],
        page=AdminPageInfo(limit=page.limit, next_cursor=next_cursor, total=total),
    )


@admin_router.get("/{provider_id}", response_model=AdminProviderOut)
async def get_provider(
    provider_id: uuid.UUID, _: AdminUser, session: SessionDep
) -> AdminProviderOut:
    return AdminProviderOut.model_validate(await ProviderService(session).get(provider_id))


@admin_router.post(
    "/{provider_id}/approve",
    responses=documents("INVALID_STATE_TRANSITION", (409, "ACCOUNT_SUSPENDED")),
    response_model=AdminProviderOut,
)
async def approve_provider(
    provider_id: uuid.UUID, admin: AdminUser, session: SessionDep, request: Request
) -> AdminProviderOut:
    profile = await ProviderService(session).approve(provider_id, admin, request)
    return AdminProviderOut.model_validate(profile)


@admin_router.post(
    "/{provider_id}/reject",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=AdminProviderOut,
)
async def reject_provider(
    provider_id: uuid.UUID,
    body: RejectRequest,
    admin: AdminUser,
    session: SessionDep,
    request: Request,
) -> AdminProviderOut:
    profile = await ProviderService(session).reject(provider_id, body.reason, admin, request)
    return AdminProviderOut.model_validate(profile)


@admin_router.post(
    "/{provider_id}/suspend",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=AdminProviderOut,
)
async def suspend_provider(
    provider_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    request: Request,
) -> AdminProviderOut:
    """Takes the provider's tours offline and closes requests still waiting for an answer.
    The travelers are notified."""
    profile = await ProviderService(session).suspend(provider_id, admin, request)
    return AdminProviderOut.model_validate(profile)


@admin_router.put("/{provider_id}/online-payments", response_model=AdminProviderOut)
async def set_online_payments(
    provider_id: uuid.UUID,
    body: OnlinePaymentsChange,
    admin: AdminUser,
    session: SessionDep,
) -> AdminProviderOut:
    """Whether travelers pay this provider's new bookings online. Bookings that were made before
    keep the way they were made."""
    profile = await ProviderService(session).set_online_payments(provider_id, body.enabled, admin)
    return AdminProviderOut.model_validate(profile)
