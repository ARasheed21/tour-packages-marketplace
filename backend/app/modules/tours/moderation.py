import uuid
from datetime import datetime

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.errors import ConflictError, NotFoundError
from app.core.pagination import PageParams, id_from_cursor, split_page
from app.modules.audit.service import record
from app.modules.tours.events import publish_tour_decision
from app.modules.tours.models import Tour, TourStatus
from app.modules.tours.repository import TourRepository
from app.modules.tours.states import TourAction, next_status
from app.modules.tours.workflow import apply_action
from app.modules.users.models import ApprovalStatus, User


class TourModerationService:
    """What platform admins do to tours."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = TourRepository(session)

    async def list_page(
        self, status: TourStatus | None, provider_id: uuid.UUID | None, params: PageParams
    ) -> tuple[list[Tour], str | None, int]:
        rows = await self.repo.list_page(
            provider_id=provider_id,
            status=status,
            limit=params.limit,
            before_id=id_from_cursor(params.cursor),
        )
        return *split_page(rows, params.limit), await self.repo.count(provider_id, status)

    async def get(self, tour_id: uuid.UUID, *, for_update: bool = False) -> Tour:
        tour = await self.repo.get(tour_id, for_update=for_update)
        if tour is None:
            raise NotFoundError("Tour not found.")
        return tour

    async def approve(
        self,
        tour_id: uuid.UUID,
        admin: User,
        request: Request | None,
        seen: datetime | None = None,
    ) -> Tour:
        """With `seen`, the submitted_at the admin looked at, only that version is approved."""
        # Provider row first, then the tour: the same order as suspending a provider. So a
        # suspension either finishes first and is seen here, or waits and then unpublishes.
        if await self.repo.lock_provider_status(tour_id) is not ApprovalStatus.approved:
            await self.get(tour_id)  # 404 when there is no such tour at all
            raise ConflictError(
                "PROVIDER_NOT_APPROVED", "The provider of this tour is not approved."
            )
        tour = await self.get(tour_id, for_update=True)
        next_status(tour.status, TourAction.approve)  # report a wrong state first
        if seen is not None and seen != tour.submitted_at:
            raise ConflictError(
                "TOUR_CHANGED",
                "The provider changed this tour after you opened it. Please review it again.",
                {"submitted_at": tour.submitted_at.isoformat() if tour.submitted_at else None},
            )
        return await self.act(tour_id, TourAction.approve, admin, request)

    async def act(
        self,
        tour_id: uuid.UUID,
        action: TourAction,
        admin: User,
        request: Request | None,
        reason: str | None = None,
    ) -> Tour:
        tour = await self.get(tour_id, for_update=True)
        await apply_action(
            self.session, tour, action, actor_id=admin.id, request=request, reason=reason
        )
        if action in (TourAction.approve, TourAction.reject):
            await publish_tour_decision(
                self.session,
                tour,
                approved=action is TourAction.approve,
                reason=reason,
                actor_id=admin.id,
            )
        await self.session.commit()
        return await self.get(tour_id)

    async def set_featured(
        self, tour_id: uuid.UUID, featured: bool, admin: User, request: Request | None
    ) -> Tour:
        tour = await self.get(tour_id, for_update=True)
        if tour.status is not TourStatus.published:
            raise ConflictError("TOUR_NOT_PUBLISHED", "Only published tours can be featured.")
        if tour.is_featured != featured:
            tour.is_featured = featured
            await record(
                self.session,
                AuditEntry(
                    actor_id=admin.id,
                    action="tour.featured" if featured else "tour.unfeatured",
                    entity_type="tour",
                    entity_id=tour.id,
                    changes={"featured": [not featured, featured]},
                ),
            )
        await self.session.commit()
        return await self.get(tour_id)
