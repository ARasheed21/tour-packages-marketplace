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
from app.core.email import Email
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnauthenticatedError
from app.core.security import verify_password_async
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


def _password_only() -> ForbiddenError:
    return ForbiddenError("ADMIN_PASSWORD_ONLY", "Admins sign in with their password.")


def _wrong_password() -> ForbiddenError:
    return ForbiddenError("WRONG_PASSWORD", "The password is incorrect.")


def _linked_email(user: User, google_email: str) -> Email:
    return Email(
        to=user.email,
        subject="Google was connected to your account",
        body=f"The Google account {google_email} can now be used to sign in to your account.\n\n"
        "If this was not you, reset your password now. That signs out every device and "
        "disconnects a Google account with a different email. Then check the sign-in methods in "
        "your profile.",
    )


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
            # Again under the lock: a password reset may have disconnected it meanwhile.
            if not await self.repo.identity_exists(linked.id):
                raise _link_required()
            if user.status is UserStatus.suspended:
                raise _suspended()
            if user.role is UserRole.admin:
                raise _password_only()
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
        self, user: User, principal: Principal, credential: str, nonce: str | None, password: str
    ) -> Email | None:
        """Only from a session that began with the password, and with the password again: proof
        the account is theirs. Returns the email that tells the owner, if this connected it."""
        if user.role is UserRole.admin:
            raise _password_only()
        if principal.auth_method != "password":
            raise ForbiddenError(
                "PASSWORD_SIGN_IN_REQUIRED",
                "Sign in with your password to connect Google to this account.",
            )
        assert self.verifier is not None
        checked = user.password_hash
        # Give the connection back while hashing, and while Google's keys load.
        await self.session.commit()
        if checked is None or not await verify_password_async(password, checked):
            raise _wrong_password()
        identity = await self.verifier.verify(credential, nonce)
        await self._still_signed_in(user.id, principal, checked)
        linked = await self.repo.identity_by_subject(GOOGLE, identity.subject)
        if linked is not None:
            if linked.user_id == user.id:
                await self.session.commit()
                return None
            raise _already_linked()
        if any(i.provider == GOOGLE for i in await self.repo.identities_of(user.id)):
            raise _already_linked()
        self.repo.add(
            UserIdentity(
                user_id=user.id,
                provider=GOOGLE,
                subject=identity.subject,
                email_at_link=identity.email,
            )
        )
        try:
            await self.session.flush()
        except IntegrityError as exc:
            await self.session.rollback()
            raise _already_linked() from exc
        await self._audit(user.id, user.id, "user.identity_linked", provider=GOOGLE)
        await self.session.commit()
        return _linked_email(user, identity.email)

    async def _still_signed_in(
        self, user_id: uuid.UUID, principal: Principal, password_hash: str
    ) -> None:
        """Lock the account, and check that it was not suspended, given a new password or signed
        out while Google was answering."""
        locked = await self.repo.lock_user(user_id)
        if locked is None or locked.status is UserStatus.suspended:
            raise _suspended()
        if locked.password_hash != password_hash:
            raise _wrong_password()
        current = (
            await self.repo.get_session_for_update(principal.session_id)
            if principal.session_id
            else None
        )
        if current is None or current.revoked_at is not None:
            raise UnauthenticatedError("SESSION_ENDED", "This sign-in was ended. Sign in again.")

    async def unlink(self, user: User, principal: Principal) -> None:
        """Also ends the sessions that Google began, except the one asking."""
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
        ended = await self.repo.revoke_sessions_by_method(
            user.id, GOOGLE, datetime.now(UTC), keep=principal.session_id
        )
        await self._audit(
            user.id, user.id, "user.identity_unlinked", provider=GOOGLE, sessions_ended=ended
        )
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
