import uuid
from datetime import datetime, time

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.clock import utc_now
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.core.pagination import PageParams, id_from_cursor, split_page
from app.modules.audit.service import record
from app.modules.bookings.events import publish_tour_time_changed
from app.modules.bookings.repository import BookingRepository
from app.modules.tours.events import publish_tour_decision
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.tours.pricing import refresh_from_price
from app.modules.tours.repository import TourRepository
from app.modules.tours.states import TourAction, next_status
from app.modules.tours.times import place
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

    # --- dates -----------------------------------------------------------------

    async def list_dates(self, tour_id: uuid.UUID) -> tuple[Tour, list[TourDate]]:
        tour = await self.get(tour_id)
        return tour, await self.repo.list_dates(tour_id)

    async def move_date(
        self,
        tour_id: uuid.UUID,
        date_id: uuid.UUID,
        start_time: time,
        admin: User,
        request: Request | None,
    ) -> tuple[TourDate, Tour]:
        """Change when a date starts, even when it has bookings: their travelers are
        told, and can cancel for free until the new start."""
        found = await self.repo.lock_own_date(date_id, None)
        if found is None or found[1].id != tour_id:
            raise NotFoundError("Tour date not found.")
        item, tour = found
        now = utc_now()
        if item.starts_at <= now:
            raise ConflictError("TOUR_DATE_PASSED", "This date has already started.")
        old_time, old_starts_at = item.start_time, item.starts_at
        item.start_time = start_time
        place(item, tour)
        if item.starts_at <= now:
            raise UnprocessableError("DATE_IN_PAST", "The tour date must start in the future.")
        if item.starts_at != old_starts_at:
            await record(
                self.session,
                AuditEntry(
                    actor_id=admin.id,
                    action="tour_date.updated",
                    entity_type="tour_date",
                    entity_id=item.id,
                    changes={
                        "start_time": [old_time.strftime("%H:%M"), start_time.strftime("%H:%M")],
                        "starts_at": [old_starts_at.isoformat(), item.starts_at.isoformat()],
                    },
                ),
            )
            await BookingRepository(self.session).start_moved(item.id, item.starts_at)
            await publish_tour_time_changed(self.session, item, old_starts_at, actor_id=admin.id)
        await refresh_from_price(self.session, tour, now)
        await self.session.commit()
        await self.session.refresh(item)
        return item, tour
