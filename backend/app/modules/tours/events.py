"""Events about tours."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import TourApprovedData, TourRejectedData
from app.core.outbox import publish
from app.modules.providers.events import provider_recipient
from app.modules.tours.models import Tour


async def publish_tour_decision(
    session: AsyncSession,
    tour: Tour,
    *,
    approved: bool,
    reason: str | None,
    actor_id: uuid.UUID,
) -> None:
    provider = await provider_recipient(session, tour.provider_id)
    if approved:
        data: TourApprovedData | TourRejectedData = TourApprovedData(
            tour_id=tour.id, tour_title=tour.title, provider=provider
        )
    else:
        data = TourRejectedData(
            tour_id=tour.id, tour_title=tour.title, reason=reason, provider=provider
        )
    await publish(session, data, actor_id=actor_id)
