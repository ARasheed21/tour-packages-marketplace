from fastapi import APIRouter, Depends, Request, status

from app import rate_policies
from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.gateway import RateLimiterDep, idempotent
from app.modules.announcements.schemas import AnnouncementCreate, AnnouncementOut
from app.modules.announcements.service import publish_announcement

admin_router = APIRouter(prefix="/admin/announcements", tags=["admin: announcements"])


async def _limit(admin: AdminUser, limiter: RateLimiterDep, request: Request) -> None:
    await limiter.hit(rate_policies.ANNOUNCEMENT, str(admin.id), request=request)


@admin_router.post(
    "",
    responses=documents("RATE_LIMITED", "IDEMPOTENCY_IN_PROGRESS", "IDEMPOTENCY_KEY_REUSED"),
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AnnouncementOut,
    dependencies=[Depends(_limit), idempotent("announcements.create")],
)
async def create_announcement(
    body: AnnouncementCreate, admin: AdminUser, session: SessionDep, request: Request
) -> AnnouncementOut:
    """Tell everyone in the audience something, in their inbox on the site. It arrives within
    seconds and cannot be taken back."""
    return AnnouncementOut.model_validate(await publish_announcement(session, admin, body, request))
