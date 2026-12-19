from fastapi import APIRouter, Depends, Request, status

from app.core import rate_limit
from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.core.rate_limit import RateLimiterDep
from app.modules.announcements.schemas import AnnouncementCreate, AnnouncementOut
from app.modules.announcements.service import publish_announcement

admin_router = APIRouter(prefix="/admin/announcements", tags=["admin: announcements"])


async def _limit(admin: AdminUser, limiter: RateLimiterDep) -> None:
    limiter.hit(rate_limit.ANNOUNCEMENT, "announcement", str(admin.id))


@admin_router.post(
    "",
    responses=documents("RATE_LIMITED"),
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AnnouncementOut,
    dependencies=[Depends(_limit)],
)
async def create_announcement(
    body: AnnouncementCreate, admin: AdminUser, session: SessionDep, request: Request
) -> AnnouncementOut:
    """Tell everyone in the audience something, in their inbox on the site. It arrives within
    seconds and cannot be taken back."""
    return AnnouncementOut.model_validate(await publish_announcement(session, admin, body, request))
