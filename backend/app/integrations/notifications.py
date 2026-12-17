"""The marketplace's implementation of the notification service's ports."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.notifications import RecipientContact
from app.modules.users.models import User, UserStatus


class UserDirectory:
    """Recipients are marketplace accounts; a recipient id is a user id as text."""

    async def resolve(self, session: AsyncSession, recipient_id: str) -> RecipientContact | None:
        try:
            user_id = uuid.UUID(recipient_id)
        except ValueError:
            return None
        user = await session.get(User, user_id)
        if user is None or user.status is UserStatus.suspended:
            return None
        return RecipientContact(user_id=recipient_id, email=user.email or None, name=user.name)
