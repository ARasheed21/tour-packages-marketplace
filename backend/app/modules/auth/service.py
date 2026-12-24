import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog
from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry, JsonScalar
from app.core.config import Settings
from app.core.email import Email
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    UnauthenticatedError,
    UnprocessableError,
)
from app.core.security import (
    create_access_token,
    hash_opaque_token,
    hash_password,
    hash_password_async,
    new_opaque_token,
    verify_password_async,
)
from app.gateway.identity import ip_prefix, user_agent_summary
from app.modules.audit.service import record
from app.modules.auth.models import AuthSession, PasswordResetToken, RefreshToken
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import ProviderRegister, TravelerRegister
from app.modules.users.models import ProviderProfile, User, UserRole, UserStatus

log = structlog.get_logger()

# Verified against when the email is unknown, so both failure paths cost one Argon2 check.
_DUMMY_HASH = hash_password("dummy-password-for-timing")


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    expires_in: int
    refresh_raw: str
    refresh_expires_at: datetime
    refresh_id: uuid.UUID
    user: User


def _invalid_credentials() -> UnauthenticatedError:
    return UnauthenticatedError("INVALID_CREDENTIALS", "Email or password is incorrect.")


def _invalid_reset_token() -> UnprocessableError:
    return UnprocessableError("INVALID_RESET_TOKEN", "The reset code is invalid or has expired.")


async def confirm_password(session: AsyncSession, user: User, password: str) -> None:
    """Somebody who is signed in shows again that the account is theirs. Commits, so that no
    connection is held while hashing."""
    checked = user.password_hash
    if checked is None:
        raise ConflictError("PASSWORD_NOT_SET", "Set a password first, with the password reset.")
    await session.commit()
    matches = await verify_password_async(password, checked)
    await session.refresh(user)
    if not matches or user.password_hash != checked:
        raise ForbiddenError("WRONG_PASSWORD", "The password is incorrect.")


def _session_ended() -> UnauthenticatedError:
    return UnauthenticatedError("SESSION_ENDED", "This sign-in was ended. Please sign in again.")


def _suspended() -> ForbiddenError:
    return ForbiddenError("ACCOUNT_SUSPENDED", "This account is suspended.")


RESET_TOKEN_TTL = timedelta(minutes=30)
RESET_DAY = timedelta(hours=24)
# A token rotated this recently is treated as a concurrent refresh (two tabs), not theft.
REFRESH_REUSE_GRACE = timedelta(seconds=10)


class ResetEmailsCapped(Exception):
    """Everybody together asked for as many reset emails as a day allows."""


def _email_taken() -> ConflictError:
    return ConflictError("EMAIL_ALREADY_REGISTERED", "An account with this email already exists.")


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.repo = AuthRepository(session)

    async def register(self, data: TravelerRegister | ProviderRegister) -> User:
        email = data.email.lower()
        if await self.repo.get_user_by_email(email) is not None:
            raise _email_taken()
        await self.session.commit()  # give the connection back while hashing
        password_hash = await hash_password_async(data.password)

        is_provider = isinstance(data, ProviderRegister)
        user = User(
            name=data.name,
            email=email,
            password_hash=password_hash,
            role=UserRole.provider if is_provider else UserRole.traveler,
            phone=data.phone,
        )
        if isinstance(data, ProviderRegister):
            user.provider_profile = ProviderProfile(
                business_name=data.business_name,
                description=data.description,
                location=data.location,
                phone=data.phone,
                contact_email=email,
            )
        else:
            user.provider_profile = None
        self.repo.add(user)
        try:
            await self.session.flush()
            await self._audit(user, "user.registered", role=user.role.value)
            await self.session.commit()
        except IntegrityError as exc:  # concurrent registration with the same email
            await self.session.rollback()
            raise _email_taken() from exc
        await self.session.refresh(user)
        return user

    async def login(self, email: str, password: str, request: Request | None = None) -> TokenPair:
        found = await self.repo.get_user_by_email(email)
        await self.session.commit()  # give the connection back while hashing
        # Accounts made with Google have no password: same answer, same time, no hint.
        has_password = found is not None and found.password_hash is not None
        checked = found.password_hash if found and found.password_hash else _DUMMY_HASH
        matches = await verify_password_async(password, checked)
        if found is None or not has_password or not matches:
            raise _invalid_credentials()
        user = await self.repo.lock_user(found.id)
        if user is None or user.password_hash != checked:  # changed while we were checking
            raise _invalid_credentials()
        if user.status is UserStatus.suspended:
            raise _suspended()
        pair = await self.start_session(user, "password", request)
        await self._audit(user, "user.logged_in")
        await self.session.commit()
        return pair

    async def start_session(self, user: User, method: str, request: Request | None) -> TokenPair:
        """A new sign-in on a device: its session row and its first tokens. Caller commits."""
        now = datetime.now(UTC)
        auth_session = AuthSession(
            id=uuid.uuid4(),
            user_id=user.id,
            auth_method=method,
            created_at=now,
            last_used_at=now,
            expires_at=now + timedelta(days=self.settings.session_absolute_days),
            user_agent_summary=user_agent_summary(
                request.headers.get("user-agent") if request else None
            ),
            ip_prefix=ip_prefix(request.client.host if request and request.client else None),
        )
        self.repo.add(auth_session)
        await self.session.flush()
        return await self._issue_tokens(user, family_id=auth_session.id)

    async def _audit(self, user: User, action: str, **facts: JsonScalar) -> None:
        await record(
            self.session,
            AuditEntry(
                actor_id=user.id,
                action=action,
                entity_type="user",
                entity_id=user.id,
                metadata={**facts} or None,
            ),
        )

    async def _issue_refresh(self, user: User, family_id: uuid.UUID) -> tuple[str, RefreshToken]:
        raw, digest = new_opaque_token()
        token = RefreshToken(
            user_id=user.id,
            token_hash=digest,
            family_id=family_id,
            expires_at=datetime.now(UTC) + timedelta(days=self.settings.refresh_token_ttl_days),
        )
        self.repo.add(token)
        await self.session.flush()
        return raw, token

    async def _issue_tokens(self, user: User, family_id: uuid.UUID) -> TokenPair:
        """The session's id is the family's: access tokens carry it as `sid`."""
        raw, token = await self._issue_refresh(user, family_id)
        return TokenPair(
            access_token=create_access_token(
                user.id,
                user.role,
                settings=self.settings,
                version=user.token_version,
                session_id=family_id,
            ),
            expires_in=self.settings.access_token_ttl_minutes * 60,
            refresh_raw=raw,
            refresh_expires_at=token.expires_at,
            refresh_id=token.id,
            user=user,
        )

    async def refresh(self, raw: str | None) -> TokenPair:
        if not raw:
            raise UnauthenticatedError()
        now = datetime.now(UTC)
        digest = hash_opaque_token(raw)
        user_id = await self.repo.owner_of_refresh(digest)
        user = await self.repo.lock_user(user_id) if user_id else None
        token = await self.repo.get_refresh_for_update(digest)
        if user is None or token is None:
            raise UnauthenticatedError()
        in_grace = (
            token.revoked_at is not None
            and token.replaced_by_id is not None
            and now - token.revoked_at <= REFRESH_REUSE_GRACE
            # Not after a logout or a new password, which end the whole session.
            and await self.repo.family_is_active(token.family_id)
        )
        if token.revoked_at is not None and not in_grace:
            # A rotated/revoked token came back: assume theft, kill the whole family.
            await self.repo.revoke_family(token.family_id, now)
            await self.session.commit()
            raise UnauthenticatedError(
                "REFRESH_TOKEN_REUSED", "This session is no longer valid. Please log in again."
            )
        if token.expires_at <= now:
            raise UnauthenticatedError()
        if user.status is UserStatus.suspended:
            raise _suspended()
        auth_session = await self._session_of(token, now)
        if auth_session.revoked_at is not None or auth_session.expires_at <= now:
            await self.repo.revoke_family(token.family_id, now)
            await self.session.commit()
            raise _session_ended()
        auth_session.last_used_at = now

        pair = await self._issue_tokens(user, family_id=token.family_id)
        if not in_grace:
            token.revoked_at = now
            token.replaced_by_id = pair.refresh_id
        await self.session.commit()
        return pair

    async def _session_of(self, token: RefreshToken, now: datetime) -> AuthSession:
        """The token's session. A family made by the previous version while this one was being
        deployed has none yet: it gets one now, as the migration gave the others."""
        found = await self.repo.get_session_for_update(token.family_id)
        if found is not None:
            return found
        created = AuthSession(
            id=token.family_id,
            user_id=token.user_id,
            auth_method="password",
            created_at=token.created_at,
            last_used_at=now,
            expires_at=token.created_at + timedelta(days=self.settings.session_absolute_days),
        )
        self.repo.add(created)
        await self.session.flush()
        return created

    async def logout(self, raw: str | None) -> None:
        if not raw:
            return
        digest = hash_opaque_token(raw)
        user_id = await self.repo.owner_of_refresh(digest)
        if user_id is None:
            return
        await self.repo.lock_user(user_id)
        token = await self.repo.get_refresh_for_update(digest)
        if token is None:
            return
        await self.repo.revoke_family(token.family_id, datetime.now(UTC))
        await self.session.commit()

    async def revoke_all_for_user(self, user_id: uuid.UUID) -> None:
        """Revoke every refresh token of a user. Caller commits."""
        await self.repo.revoke_all_for_user(user_id, datetime.now(UTC))

    async def forgot_password(self, email: str) -> Email | None:
        """The email to send, if there is such an account. Never tell the caller which it was.

        Raises ResetEmailsCapped when everybody together used up the day's emails."""
        user = await self.repo.get_user_by_email(email)
        if user is None or user.status is UserStatus.suspended:
            return None
        own, everyone = await self.repo.count_resets_since(datetime.now(UTC) - RESET_DAY, user.id)
        if own >= self.settings.reset_email_account_daily_cap:
            log.warning("reset_email_capped", user_id=str(user.id))
            return None
        if everyone >= self.settings.reset_email_daily_cap:
            log.warning("reset_emails_capped", sent=everyone)
            raise ResetEmailsCapped()
        raw, digest = new_opaque_token()
        self.repo.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=digest,
                expires_at=datetime.now(UTC) + RESET_TOKEN_TTL,
            )
        )
        await self.session.commit()
        minutes = int(RESET_TOKEN_TTL.total_seconds() // 60)
        return Email(
            to=user.email,
            subject="Reset your password",
            body=f"If you did not ask for this, ignore this email. The code below works for "
            f"{minutes} minutes.\n\nUse this code to reset your password: {raw}",
        )

    async def reset_password(
        self, token: str, new_password: str, request: Request | None = None
    ) -> Email | None:
        """Returns the email to send when this also disconnected a Google account."""
        now = datetime.now(UTC)
        digest = hash_opaque_token(token)
        if (user_id := await self.repo.owner_of_usable_reset(digest, now)) is None:
            raise _invalid_reset_token()
        await self.session.commit()  # give the connection back while hashing
        password_hash = await hash_password_async(new_password)

        user = await self.repo.lock_user(user_id)
        # Again under the lock: a simultaneous request may have used the code meanwhile.
        if (
            user is None
            or user.status is UserStatus.suspended
            or await self.repo.owner_of_usable_reset(digest, now) is None
        ):
            raise _invalid_reset_token()
        user.password_hash = password_hash
        # All of them: a code from an earlier email must not work after this.
        await self.repo.use_reset_tokens(user.id, now)
        await self.repo.revoke_all_for_user(user.id, now)
        # Whoever had the account before may have connected their own Google account to it. One
        # with the account's own email stays: Google checked that it belongs to that address.
        # Admins sign in with the password only.
        removed = await self.repo.remove_identities(
            user.id, keep_email=None if user.role is UserRole.admin else user.email
        )
        await self._audit(user, "user.password_reset")
        if removed:
            await self._audit(
                user, "user.identity_unlinked", provider="google", reason="password_reset"
            )
        await self.session.commit()
        if not removed:
            return None
        return Email(
            to=user.email,
            subject="Google was disconnected from your account",
            body="Your password was reset, so we disconnected the Google account "
            f"{removed[0]} from your account. It can no longer be used to sign in.\n\n"
            "If it is yours, sign in with your new password and connect it again from your "
            "profile. If you do not know it, someone else had access to your account: check "
            "your profile and your recent activity.",
        )
