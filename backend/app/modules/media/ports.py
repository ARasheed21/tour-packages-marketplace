"""What the media service needs from its host, which implements it (app/integrations/media.py)."""

import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Item:
    """What an access rule may look at."""

    id: uuid.UUID
    owner_id: uuid.UUID
    purpose: str
    attached_type: str | None
    attached_id: uuid.UUID | None


class MediaAccess(Protocol):
    async def may_upload(self, session: AsyncSession, user_id: uuid.UUID, purpose: str) -> bool:
        """Whether this user may upload files of this purpose at all."""
        ...

    async def may_read(self, session: AsyncSession, user_id: uuid.UUID, item: Item) -> bool:
        """Whether this user may see an item that is not their own. Admins, for example."""
        ...
