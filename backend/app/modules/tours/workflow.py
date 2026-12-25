import uuid

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.clock import utc_now
from app.modules.audit.service import record
from app.modules.tours.models import Tour, TourStatus
from app.modules.tours.pricing import refresh_from_price
from app.modules.tours.states import TourAction, next_status

_AUDIT_ACTIONS = {
    TourAction.submit: "tour.submitted",
    TourAction.approve: "tour.approved",
    TourAction.reject: "tour.rejected",
    TourAction.unpublish: "tour.unpublished",
    TourAction.hide: "tour.hidden",
    TourAction.restore: "tour.restored",
    TourAction.archive: "tour.archived",
}


async def apply_action(
    session: AsyncSession,
    tour: Tour,
    action: TourAction,
    *,
    actor_id: uuid.UUID,
    request: Request | None,
    reason: str | None = None,
) -> None:
    """Move a locked tour to its next status and audit it. The caller commits."""
    previous = tour.status
    tour.status = next_status(previous, action)
    if action is TourAction.reject:
        tour.rejection_reason = reason
    elif action is TourAction.submit:
        tour.rejection_reason = None
        tour.submitted_at = utc_now()
    if tour.status is TourStatus.published:
        # First publication only, so resubmitting can't bump a tour to the top of "newest".
        tour.published_at = tour.published_at or utc_now()
        # While it was offline its dates could pass or sell out, and nothing corrected this.
        await refresh_from_price(session, tour, utc_now())
    else:
        tour.is_featured = False
    await record(
        session,
        AuditEntry(
            actor_id=actor_id,
            action=_AUDIT_ACTIONS[action],
            entity_type="tour",
            entity_id=tour.id,
            changes={"status": [previous.value, tour.status.value]},
            note=reason,
        ),
    )
