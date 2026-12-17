"""Events about reviews."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import ReviewSubmittedData
from app.core.outbox import publish
from app.modules.providers.events import provider_recipient
from app.modules.reviews.models import Review
from app.modules.tours.models import Tour


async def publish_review_submitted(
    session: AsyncSession, review: Review, tour: Tour, *, actor_id: uuid.UUID
) -> None:
    data = ReviewSubmittedData(
        review_id=review.id,
        tour_id=tour.id,
        tour_title=tour.title,
        rating=review.rating,
        provider=await provider_recipient(session, tour.provider_id),
    )
    await publish(session, data, actor_id=actor_id)
