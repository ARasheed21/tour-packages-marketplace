"""Reads and writes of the inbox: always one recipient's own in-app notifications."""

import uuid
from datetime import datetime

from sqlalchemy import func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.pagination import decode_cursor, encode_cursor, invalid_cursor
from app.modules.notifications.models import Notification

N = Notification


def read_cursor(cursor: str | None) -> tuple[datetime, uuid.UUID] | None:
    if not cursor:
        return None
    data = decode_cursor(cursor)
    try:
        return datetime.fromisoformat(str(data["c"])), uuid.UUID(str(data["id"]))
    except (KeyError, ValueError) as exc:
        raise invalid_cursor() from exc


def make_cursor(item: Notification) -> str:
    return encode_cursor({"c": item.created_at.isoformat(), "id": str(item.id)})


class InboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def page(
        self,
        recipient_id: str,
        *,
        unread: bool,
        limit: int,
        after: tuple[datetime, uuid.UUID] | None,
    ) -> list[Notification]:
        """Newest first; `limit + 1` rows, keyset on (created_at, id)."""
        stmt = select(N).where(N.recipient_id == recipient_id, N.in_app)
        if unread:
            stmt = stmt.where(N.read_at.is_(None))
        if after is not None:
            stmt = stmt.where(tuple_(N.created_at, N.id) < tuple_(*after))
        stmt = stmt.order_by(N.created_at.desc(), N.id.desc()).limit(limit + 1)
        return list((await self.session.execute(stmt)).scalars())

    async def unread_count(self, recipient_id: str) -> int:
        stmt = select(func.count()).where(
            N.recipient_id == recipient_id, N.in_app, N.read_at.is_(None)
        )
        return (await self.session.execute(stmt)).scalar_one()

    async def mark_read(self, recipient_id: str, notification_id: uuid.UUID) -> bool:
        """False when the caller has no such notification. Reading twice keeps the first time."""
        found = await self.session.scalar(
            select(N.id).where(N.id == notification_id, N.recipient_id == recipient_id, N.in_app)
        )
        if found is None:
            return False
        await self.session.execute(
            update(N).where(N.id == notification_id, N.read_at.is_(None)).values(read_at=utc_now())
        )
        return True

    async def mark_all_read(self, recipient_id: str) -> None:
        await self.session.execute(
            update(N)
            .where(N.recipient_id == recipient_id, N.in_app, N.read_at.is_(None))
            .values(read_at=utc_now())
        )
