from fastapi import APIRouter, Request

from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.core.errors import UnprocessableError
from app.modules.payments.api import PaymentsDep, shortest_wait
from app.modules.settings.schemas import PlatformSettings, PlatformSettingsUpdate
from app.modules.settings.service import load_settings, update_settings

admin_router = APIRouter(prefix="/admin/settings", tags=["admin: settings"])


@admin_router.get("", response_model=PlatformSettings)
async def get_platform_settings(_: AdminUser, session: SessionDep) -> PlatformSettings:
    return await load_settings(session)


@admin_router.patch(
    "", responses=documents("PAYOUT_WAIT_TOO_SHORT"), response_model=PlatformSettings
)
async def update_platform_settings(
    body: PlatformSettingsUpdate,
    admin: AdminUser,
    session: SessionDep,
    request: Request,
    payments: PaymentsDep,
) -> PlatformSettings:
    wait, shortest = body.payout_wait_days, shortest_wait(payments.mode)
    if wait is not None and wait < shortest:
        raise UnprocessableError(
            "PAYOUT_WAIT_TOO_SHORT",
            f"With real payments, payouts wait at least {shortest} days.",
        )
    return await update_settings(session, body, admin, request)
