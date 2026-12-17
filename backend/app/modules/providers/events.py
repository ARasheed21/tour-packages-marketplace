"""Events about providers, and the recipient helper the other modules' events share."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import ProviderApprovedData, ProviderRejectedData, Recipient
from app.core.outbox import publish
from app.modules.users.models import ProviderProfile, User


def recipient_of(user: User) -> Recipient:
    """Always the account's own address, never a contact address typed into a form."""
    return Recipient(user_id=user.id, email=user.email, name=user.name)


async def provider_recipient(session: AsyncSession, provider_id: uuid.UUID) -> Recipient:
    """The account behind a provider profile."""
    stmt = (
        select(User)
        .join(ProviderProfile, ProviderProfile.user_id == User.id)
        .where(ProviderProfile.id == provider_id)
    )
    return recipient_of((await session.execute(stmt)).scalar_one())


async def publish_provider_decision(
    session: AsyncSession,
    profile: ProviderProfile,
    *,
    approved: bool,
    reason: str | None,
    actor_id: uuid.UUID,
) -> None:
    recipient = await provider_recipient(session, profile.id)
    if approved:
        data: ProviderApprovedData | ProviderRejectedData = ProviderApprovedData(
            provider_id=profile.id, business_name=profile.business_name, provider=recipient
        )
    else:
        data = ProviderRejectedData(
            provider_id=profile.id,
            business_name=profile.business_name,
            reason=reason,
            provider=recipient,
        )
    await publish(session, data, actor_id=actor_id)
