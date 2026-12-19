from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.contracts.events import AnnouncementPublishedData
from app.core.outbox import publish
from app.modules.announcements.models import Announcement
from app.modules.announcements.schemas import AnnouncementCreate
from app.modules.audit.service import record
from app.modules.users.models import User


async def publish_announcement(
    session: AsyncSession, admin: User, data: AnnouncementCreate, request: Request | None
) -> Announcement:
    """Save it and queue its event together. The worker brings it to the inboxes."""
    announcement = Announcement(**data.model_dump(), created_by=admin.id)
    session.add(announcement)
    await session.flush()
    await record(
        session,
        AuditEntry(
            actor_id=admin.id,
            action="announcement.published",
            entity_type="announcement",
            entity_id=announcement.id,
            metadata={"audience": data.audience},
        ),
    )
    await publish(
        session,
        AnnouncementPublishedData(announcement_id=announcement.id, **data.model_dump()),
        actor_id=admin.id,
    )
    await session.commit()
    return announcement
