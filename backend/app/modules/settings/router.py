from fastapi import APIRouter, Request

from app.core.deps import AdminUser, SessionDep
from app.modules.settings.schemas import PlatformSettings, PlatformSettingsUpdate
from app.modules.settings.service import load_settings, update_settings

admin_router = APIRouter(prefix="/admin/settings", tags=["admin: settings"])


@admin_router.get("", response_model=PlatformSettings)
async def get_platform_settings(_: AdminUser, session: SessionDep) -> PlatformSettings:
    return await load_settings(session)


@admin_router.patch("", response_model=PlatformSettings)
async def update_platform_settings(
    body: PlatformSettingsUpdate, admin: AdminUser, session: SessionDep, request: Request
) -> PlatformSettings:
    return await update_settings(session, body, admin, request)
