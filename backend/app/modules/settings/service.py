from fastapi import Request
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.service import record_audit
from app.modules.settings.models import PlatformSetting
from app.modules.settings.schemas import PlatformSettings, PlatformSettingsUpdate
from app.modules.users.models import User


async def load_settings(session: AsyncSession) -> PlatformSettings:
    rows = await session.execute(select(PlatformSetting.key, PlatformSetting.value))
    return PlatformSettings.model_validate({key: value for key, value in rows})


async def update_settings(
    session: AsyncSession, data: PlatformSettingsUpdate, admin: User, request: Request | None
) -> PlatformSettings:
    # One change at a time, so the audit log always shows the true old value.
    await session.execute(text("LOCK TABLE platform_settings IN SHARE ROW EXCLUSIVE MODE"))
    current = (await load_settings(session)).model_dump()
    wanted = data.model_dump(exclude_unset=True)
    changes = {k: [current[k], v] for k, v in wanted.items() if v != current[k]}
    for key, (_, value) in changes.items():
        await session.merge(PlatformSetting(key=key, value=value))
    if changes:
        await record_audit(
            session,
            actor_id=admin.id,
            action="settings.updated",
            entity_type="settings",
            entity_id=None,
            metadata={"changes": changes},
            request=request,
        )
    await session.commit()
    return await load_settings(session)
