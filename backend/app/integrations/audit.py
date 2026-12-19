"""The marketplace side of the audit service: who an actor is."""

import uuid
from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User


class UserActorDirectory:
    """Actors are marketplace accounts."""

    async def names(
        self, session: AsyncSession, ids: Collection[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[str, str | None]]:
        stmt = select(User.id, User.name, User.email).where(User.id.in_(ids))
        return {row.id: (row.name, row.email) for row in await session.execute(stmt)}
