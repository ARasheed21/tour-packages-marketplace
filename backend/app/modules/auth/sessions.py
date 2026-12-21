"""Where a person is signed in (GW§7.3): list sessions, end one, end the others; admins end
all of an account's sessions. Ending one stops its access token at the next request."""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.audit import AuditEntry, JsonScalar
from app.core.clock import utc_now
from app.core.errors import NotFoundError
from app.modules.audit.service import record
from app.modules.auth.models import AuthSession
from app.modules.auth.repository import AuthRepository
from app.modules.users.models import User


class SessionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = AuthRepository(session)

    async def list(self, user: User) -> list[AuthSession]:
        found = await self.repo.active_sessions(user.id, utc_now())
        await self.session.commit()
        return list(found)

    async def end(self, user: User, session_id: uuid.UUID) -> None:
        await self.repo.lock_user(user.id)  # lock order: the account, then its sessions
        found = await self.repo.get_session_for_update(session_id)
        if found is None or found.user_id != user.id or found.revoked_at is not None:
            raise NotFoundError()
        await self.repo.revoke_family(session_id, utc_now())
        await self._audit(user.id, user.id, "user.session_ended", session_id=str(session_id))
        await self.session.commit()

    async def end_others(self, user: User, current: uuid.UUID | None) -> int:
        await self.repo.lock_user(user.id)
        now = utc_now()
        ended = [s.id for s in await self.repo.active_sessions(user.id, now) if s.id != current]
        for session_id in ended:
            await self.repo.revoke_family(session_id, now)
        if ended:
            await self._audit(user.id, user.id, "user.sessions_ended", count=len(ended))
        await self.session.commit()
        return len(ended)

    async def end_all(self, user_id: uuid.UUID, admin: User) -> None:
        """An admin signs an account out everywhere (as suspending does, without suspending)."""
        if await self.repo.lock_user(user_id) is None:
            raise NotFoundError()
        await self.repo.revoke_all_for_user(user_id, utc_now())
        await self._audit(admin.id, user_id, "user.sessions_ended", by="admin")
        await self.session.commit()

    async def _audit(
        self, actor: uuid.UUID, user_id: uuid.UUID, action: str, **facts: JsonScalar
    ) -> None:
        await record(
            self.session,
            AuditEntry(
                actor_id=actor,
                action=action,
                entity_type="user",
                entity_id=user_id,
                metadata=facts or None,
            ),
        )


async def forget_session_details(
    sessions: async_sessionmaker[AsyncSession], now: datetime, days: int, limit: int = 1000
) -> int:
    """Clear the address prefix and browser of sessions older than the address retention."""
    async with sessions() as db, db.begin():
        stmt = (
            select(AuthSession.id)
            .where(
                AuthSession.created_at < now - timedelta(days=days),
                or_(
                    AuthSession.ip_prefix.is_not(None), AuthSession.user_agent_summary.is_not(None)
                ),
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        ids = (await db.scalars(stmt)).all()
        if ids:
            await db.execute(
                update(AuthSession)
                .where(AuthSession.id.in_(ids))
                .values(ip_prefix=None, user_agent_summary=None)
            )
    return len(ids)
