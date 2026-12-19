"""What the audit service needs from its host, which implements it."""

import uuid
from collections.abc import Collection
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession


class ActorDirectory(Protocol):
    async def names(
        self, session: AsyncSession, ids: Collection[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[str, str | None]]:
        """The name and email of each actor. One who no longer exists is left out: an entry
        may outlive its actor."""
        ...
