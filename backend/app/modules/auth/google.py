"""Google sign-in and linking (GW§7.4).

Keyed on Google's `sub`, never on the email. A Google account whose email already has an
account here is not linked automatically: whoever registered that email first might not be its
owner, since we do not verify the emails of password sign-ups (Q3). The person signs in with the
password once and links Google from their account."""

import uuid
from datetime import UTC, datetime

from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry, JsonScalar
from app.core.config import Settings
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.gateway.identity import GoogleIdentity, GoogleVerifier, Principal
from app.modules.audit.service import record
from app.modules.auth.models import UserIdentity
from app.modules.auth.repository import AuthRepository
from app.modules.auth.service import AuthService, TokenPair
from app.modules.users.models import User, UserRole, UserStatus

GOOGLE = "google"
NAME_MAX = 120


def _link_required() -> ConflictError:
    return ConflictError(
        "ACCOUNT_EXISTS_LINK_REQUIRED",
        "An account with this email already exists. Sign in with your password, then connect "
        "Google from your account.",
    )


def _already_linked() -> ConflictError:
    return ConflictError(
        "IDENTITY_ALREADY_LINKED", "This Google account is already connected to an account."
    )


def _suspended() -> ForbiddenError:
    return ForbiddenError("ACCOUNT_SUSPENDED", "This account is suspended.")


def _name_for(identity: GoogleIdentity) -> str:
    name = (identity.name or "").strip() or identity.email.split("@", 1)[0]
    return name[:NAME_MAX]


class GoogleSignIn:
    def __init__(
        self, session: AsyncSession, settings: Settings, verifier: GoogleVerifier | None
    ) -> None:
        self.session = session
        self.settings = settings
        self.verifier = verifier
        self.repo = AuthRepository(session)
        self.auth = AuthService(session, settings)

    async def sign_in(self, credential: str, nonce: str | None, request: Request) -> TokenPair:
        assert self.verifier is not None
        identity = await self.verifier.verify(credential, nonce)  # before taking a connection
        now = datetime.now(UTC)
        linked = await self.repo.identity_by_subject(GOOGLE, identity.subject)
        if linked is not None:
            user = await self.repo.lock_user(linked.user_id)
            if user is None:
                raise _link_required()  # pragma: no cover - the identity goes with the user
            if user.status is UserStatus.suspended:
                raise _suspended()
            linked.last_used_at = now
            pair = await self.auth.start_session(user, GOOGLE, request)
            await self._audit(user.id, user.id, "user.logged_in", method=GOOGLE)
            await self.session.commit()
            return pair
        if await self.repo.get_user_by_email(identity.email) is not None:
            raise _link_required()
        return await self._register(identity, now, request)

    async def _register(
        self, identity: GoogleIdentity, now: datetime, request: Request
    ) -> TokenPair:
        """A new traveler with no password (Q4: providers register with the form)."""
        user = User(
            name=_name_for(identity),
            email=identity.email,
            password_hash=None,
            role=UserRole.traveler,
            email_verified_at=now,
        )
        user.provider_profile = None
        self.repo.add(user)
        try:
            await self.session.flush()
            self.repo.add(
                UserIdentity(
                    user_id=user.id,
                    provider=GOOGLE,
                    subject=identity.subject,
                    email_at_link=identity.email,
                    last_used_at=now,
                )
            )
            await self.session.flush()
        except IntegrityError as exc:  # the same email or Google account, at the same moment
            await self.session.rollback()
            raise _link_required() from exc
        await self._audit(user.id, user.id, "user.registered", role=user.role.value, method=GOOGLE)
        pair = await self.auth.start_session(user, GOOGLE, request)
        await self._audit(user.id, user.id, "user.logged_in", method=GOOGLE)
        await self.session.commit()
        return pair

    async def link(
        self, user: User, principal: Principal, credential: str, nonce: str | None
    ) -> UserIdentity:
        """Only from a session that began with the password: proof the account is theirs."""
        if principal.auth_method != "password":
            raise ForbiddenError(
                "PASSWORD_SIGN_IN_REQUIRED",
                "Sign in with your password to connect Google to this account.",
            )
        assert self.verifier is not None
        await self.session.commit()  # give the connection back while Google's keys load
        identity = await self.verifier.verify(credential, nonce)
        await self.repo.lock_user(user.id)
        linked = await self.repo.identity_by_subject(GOOGLE, identity.subject)
        if linked is not None:
            if linked.user_id == user.id:
                await self.session.commit()
                return linked
            raise _already_linked()
        if any(i.provider == GOOGLE for i in await self.repo.identities_of(user.id)):
            raise _already_linked()
        created = UserIdentity(
            user_id=user.id,
            provider=GOOGLE,
            subject=identity.subject,
            email_at_link=identity.email,
        )
        self.repo.add(created)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            await self.session.rollback()
            raise _already_linked() from exc
        await self._audit(user.id, user.id, "user.identity_linked", provider=GOOGLE)
        await self.session.commit()
        return created

    async def unlink(self, user: User) -> None:
        locked = await self.repo.lock_user(user.id)
        assert locked is not None
        found = [i for i in await self.repo.identities_of(user.id) if i.provider == GOOGLE]
        if not found:
            raise NotFoundError()
        if locked.password_hash is None:
            raise ConflictError(
                "LAST_SIGN_IN_METHOD",
                "Google is the only way into this account. Set a password first "
                '(use "Forgot password").',
            )
        await self.session.delete(found[0])
        await self._audit(user.id, user.id, "user.identity_unlinked", provider=GOOGLE)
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
