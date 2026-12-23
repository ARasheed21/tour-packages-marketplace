import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, exists, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import AuthSession, PasswordResetToken, RefreshToken, UserIdentity
from app.modules.users.models import User


class AuthRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_user_by_email(self, email: str) -> User | None:
        stmt = select(User).where(func.lower(User.email) == email.lower())
        return (await self.session.execute(stmt)).scalar_one_or_none()

    def add(self, obj: object) -> None:
        self.session.add(obj)

    async def lock_user(self, user_id: uuid.UUID) -> User | None:
        """The account as it is now, unchanged until commit. Take it before any token row, so that
        changing a password or suspending an account also ends sessions being made right now."""
        stmt = (
            select(User)
            .where(User.id == user_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def owner_of_refresh(self, token_hash: str) -> uuid.UUID | None:
        stmt = select(RefreshToken.user_id).where(RefreshToken.token_hash == token_hash)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def owner_of_usable_reset(self, token_hash: str, now: datetime) -> uuid.UUID | None:
        stmt = select(PasswordResetToken.user_id).where(
            PasswordResetToken.token_hash == token_hash,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_refresh_for_update(self, token_hash: str) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def family_is_active(self, family_id: uuid.UUID) -> bool:
        stmt = select(
            exists().where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        )
        return (await self.session.execute(stmt)).scalar_one()

    async def revoke_family(self, family_id: uuid.UUID, at: datetime) -> None:
        """End one session: its refresh tokens, and its access tokens at their next request."""
        await self.session.execute(
            update(AuthSession)
            .where(AuthSession.id == family_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=at)
        )
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=at)
        )

    async def revoke_all_for_user(self, user_id: uuid.UUID, at: datetime) -> None:
        """End every session at once: the refresh tokens, and the access tokens still running."""
        await self.session.execute(
            update(User).where(User.id == user_id).values(token_version=User.token_version + 1)
        )
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=at)
        )
        await self.session.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=at)
        )

    async def count_resets_since(self, since: datetime, user_id: uuid.UUID) -> tuple[int, int]:
        """Reset codes made since then: for this account, and for everybody. Counted from the
        table, so it holds across restarts. The lock, until the commit, makes two requests count
        one after the other."""
        await self.session.execute(text("SELECT pg_advisory_xact_lock(hashtext('reset-emails'))"))
        row = (
            await self.session.execute(
                select(
                    func.count().filter(PasswordResetToken.user_id == user_id), func.count()
                ).where(PasswordResetToken.created_at > since)
            )
        ).one()
        return row[0], row[1]

    async def use_reset_tokens(self, user_id: uuid.UUID, at: datetime) -> None:
        await self.session.execute(
            update(PasswordResetToken)
            .where(PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_(None))
            .values(used_at=at)
        )

    # --- sessions -------------------------------------------------------------------------

    async def get_session_for_update(self, session_id: uuid.UUID) -> AuthSession | None:
        stmt = (
            select(AuthSession)
            .where(AuthSession.id == session_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def active_sessions(self, user_id: uuid.UUID, now: datetime) -> Sequence[AuthSession]:
        """Sessions that can still be used: not ended, within their absolute limit, and with a
        refresh token that has not expired (so used within the idle limit)."""
        usable = exists().where(
            RefreshToken.family_id == AuthSession.id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > now,
        )
        stmt = (
            select(AuthSession)
            .where(
                AuthSession.user_id == user_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
                usable,
            )
            .order_by(AuthSession.last_used_at.desc())
            .limit(100)
        )
        return (await self.session.scalars(stmt)).all()

    # --- identities -----------------------------------------------------------------------

    async def identity_by_subject(self, provider: str, subject: str) -> UserIdentity | None:
        stmt = select(UserIdentity).where(
            UserIdentity.provider == provider, UserIdentity.subject == subject
        )
        return (await self.session.scalars(stmt)).first()

    async def identity_exists(self, identity_id: uuid.UUID) -> bool:
        return (
            await self.session.execute(select(exists().where(UserIdentity.id == identity_id)))
        ).scalar_one()

    async def identities_of(self, user_id: uuid.UUID) -> Sequence[UserIdentity]:
        stmt = select(UserIdentity).where(UserIdentity.user_id == user_id)
        return (await self.session.scalars(stmt)).all()

    async def remove_identities(
        self, user_id: uuid.UUID, *, keep_email: str | None = None
    ) -> Sequence[str]:
        """Disconnect the other ways in, and return their emails. `keep_email` spares the ones
        with that email."""
        stmt = delete(UserIdentity).where(UserIdentity.user_id == user_id)
        if keep_email is not None:
            stmt = stmt.where(func.lower(UserIdentity.email_at_link) != keep_email.lower())
        return (await self.session.scalars(stmt.returning(UserIdentity.email_at_link))).all()

    async def revoke_sessions_by_method(
        self, user_id: uuid.UUID, method: str, at: datetime, *, keep: uuid.UUID | None
    ) -> int:
        """End the sessions that began this way, except `keep`. Returns how many."""
        stmt = select(AuthSession.id).where(
            AuthSession.user_id == user_id,
            AuthSession.auth_method == method,
            AuthSession.revoked_at.is_(None),
        )
        ids = [i for i in (await self.session.scalars(stmt)).all() if i != keep]
        for session_id in ids:
            await self.revoke_family(session_id, at)
        return len(ids)
