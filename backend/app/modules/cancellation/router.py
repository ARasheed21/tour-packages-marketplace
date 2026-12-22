import uuid

from fastapi import APIRouter, status

from app.core.deps import AdminUser, ProviderUser, SessionDep
from app.core.error_catalog import documents
from app.modules.cancellation.schemas import (
    CancellationPolicyCreate,
    CancellationPolicyOut,
    CancellationPolicyUpdate,
)
from app.modules.cancellation.service import CancellationPolicyService

router = APIRouter(prefix="/cancellation-policies", tags=["provider: tours"])
admin_router = APIRouter(
    prefix="/admin/cancellation-policies", tags=["admin: cancellation policies"]
)


@router.get("", response_model=list[CancellationPolicyOut])
async def list_cancellation_policies(
    _: ProviderUser, session: SessionDep
) -> list[CancellationPolicyOut]:
    """The policies a provider can choose from, the default first."""
    items = await CancellationPolicyService(session).list_all(only_active=True)
    return [CancellationPolicyOut.model_validate(i) for i in items]


@admin_router.get("", response_model=list[CancellationPolicyOut])
async def admin_list_cancellation_policies(
    _: AdminUser, session: SessionDep
) -> list[CancellationPolicyOut]:
    items = await CancellationPolicyService(session).list_all()
    return [CancellationPolicyOut.model_validate(i) for i in items]


@admin_router.post(
    "",
    responses=documents("NAME_TAKEN"),
    status_code=status.HTTP_201_CREATED,
    response_model=CancellationPolicyOut,
)
async def create_cancellation_policy(
    body: CancellationPolicyCreate, admin: AdminUser, session: SessionDep
) -> CancellationPolicyOut:
    """Providers can choose it at once. Its rules can't be changed and it can't be deleted."""
    return CancellationPolicyOut.model_validate(
        await CancellationPolicyService(session).create(body, admin)
    )


@admin_router.patch(
    "/{policy_id}",
    responses=documents("NAME_TAKEN", "CANCELLATION_POLICY_INACTIVE"),
    response_model=CancellationPolicyOut,
)
async def update_cancellation_policy(
    policy_id: uuid.UUID,
    body: CancellationPolicyUpdate,
    admin: AdminUser,
    session: SessionDep,
) -> CancellationPolicyOut:
    """Correct the text, switch it on or off, or make it the one new tours start with."""
    return CancellationPolicyOut.model_validate(
        await CancellationPolicyService(session).update(policy_id, body, admin)
    )
