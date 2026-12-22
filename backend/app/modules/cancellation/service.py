import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cancellation.models import CancellationPolicy
from app.modules.cancellation.terms import CancellationTerms


async def default_policy(session: AsyncSession) -> CancellationPolicy:
    """What a tour starts with. The migration made one, and it can't be switched off."""
    stmt = select(CancellationPolicy).where(CancellationPolicy.is_default)
    return (await session.execute(stmt)).scalar_one()


async def policy_terms(session: AsyncSession, policy_id: uuid.UUID | None) -> CancellationTerms:
    """The terms of a tour's policy, for the copy on a booking. A tour made by the version
    before policies existed has none yet: the default counts for it."""
    if policy_id is None:
        return (await default_policy(session)).terms
    return (await session.get_one(CancellationPolicy, policy_id)).terms
