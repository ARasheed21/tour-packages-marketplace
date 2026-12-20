"""The marketplace side of the media service: who may upload what, and who may see what."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.media.ports import Item
from app.modules.users.models import ApprovalStatus, User, UserRole, UserStatus

# Who may upload each purpose (M§6, Task M1.5). A purpose missing here is refused to everyone.
_ANY_USER = frozenset(UserRole)
_PROVIDER = frozenset({UserRole.provider})
UPLOADERS: dict[str, frozenset[UserRole]] = {
    "tour_photo": _PROVIDER,  # and approved, see below
    "provider_logo": _PROVIDER,
    "document": _PROVIDER,
    "avatar": _ANY_USER,
    "review_photo": _ANY_USER,
}
NEEDS_APPROVAL = frozenset({"tour_photo"})


class MarketplaceMediaAccess:
    async def may_upload(self, session: AsyncSession, user_id: uuid.UUID, purpose: str) -> bool:
        user = await session.get(User, user_id)  # usually loaded already by the route
        if user is None or user.status is not UserStatus.active:
            return False
        if user.role not in UPLOADERS.get(purpose, frozenset()):
            return False
        if purpose in NEEDS_APPROVAL:
            profile = user.provider_profile
            return profile is not None and profile.approval_status is ApprovalStatus.approved
        return True

    async def may_read(self, session: AsyncSession, user_id: uuid.UUID, item: Item) -> bool:
        """Admins see everything. Later: a provider sees a traveler's document for a booking."""
        user = await session.get(User, user_id)
        return user is not None and user.role is UserRole.admin
