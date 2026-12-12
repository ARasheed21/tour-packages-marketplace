import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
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
from app.modules.auth.models import PasswordResetToken, RefreshToken
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import ProviderRegister, TravelerRegister
from app.modules.users.models import ProviderProfile, User, UserRole, UserStatus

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


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    body: str


def _invalid_credentials() -> UnauthenticatedError:
    return UnauthenticatedError("INVALID_CREDENTIALS", "Email or password is incorrect.")


def _suspended() -> ForbiddenError:
    return ForbiddenError("ACCOUNT_SUSPENDED", "This account is suspended.")


RESET_TOKEN_TTL = timedelta(minutes=30)
# A token rotated this recently is treated as a concurrent refresh (two tabs), not theft.
REFRESH_REUSE_GRACE = timedelta(seconds=10)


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

        is_provider = isinstance(data, ProviderRegister)
        user = User(
            name=data.name,
            email=email,
            password_hash=await hash_password_async(data.password),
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
            await self.session.commit()
        except IntegrityError as exc:  # concurrent registration with the same email
            await self.session.rollback()
            raise _email_taken() from exc
        await self.session.refresh(user)
        return user

    async def login(self, email: str, password: str) -> TokenPair:
        user = await self.repo.get_user_by_email(email)
        if user is None:
            await verify_password_async(password, _DUMMY_HASH)
            raise _invalid_credentials()
        if not await verify_password_async(password, user.password_hash):
            raise _invalid_credentials()
        if user.status is UserStatus.suspended:
            raise _suspended()
        pair = await self._issue_tokens(user, family_id=None)
        await self.session.commit()
        return pair

    async def _issue_refresh(
        self, user: User, family_id: uuid.UUID | None
    ) -> tuple[str, RefreshToken]:
        raw, digest = new_opaque_token()
        token = RefreshToken(
            user_id=user.id,
            token_hash=digest,
            family_id=family_id or uuid.uuid4(),
            expires_at=datetime.now(UTC) + timedelta(days=self.settings.refresh_token_ttl_days),
        )
        self.repo.add(token)
        await self.session.flush()
        return raw, token

    async def _issue_tokens(self, user: User, family_id: uuid.UUID | None) -> TokenPair:
        raw, token = await self._issue_refresh(user, family_id)
        return TokenPair(
            access_token=create_access_token(user.id, user.role, settings=self.settings),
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
        token = await self.repo.get_refresh_for_update(hash_opaque_token(raw))
        if token is None:
            raise UnauthenticatedError()
        in_grace = (
            token.revoked_at is not None
            and token.replaced_by_id is not None
            and now - token.revoked_at <= REFRESH_REUSE_GRACE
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
        user = await self.repo.get_user(token.user_id)
        if user is None:
            raise UnauthenticatedError()
        if user.status is UserStatus.suspended:
            raise _suspended()

        pair = await self._issue_tokens(user, family_id=token.family_id)
        if not in_grace:
            token.revoked_at = now
            token.replaced_by_id = pair.refresh_id
        await self.session.commit()
        return pair

    async def logout(self, raw: str | None) -> None:
        if not raw:
            return
        token = await self.repo.get_refresh_for_update(hash_opaque_token(raw))
        if token is None:
            return
        await self.repo.revoke_family(token.family_id, datetime.now(UTC))
        await self.session.commit()

    async def revoke_all_for_user(self, user_id: uuid.UUID) -> None:
        """Revoke every refresh token of a user. Caller commits."""
        await self.repo.revoke_all_for_user(user_id, datetime.now(UTC))

    async def forgot_password(self, email: str) -> Email | None:
        """The email to send, if there is such an account. Never tell the caller which it was."""
        user = await self.repo.get_user_by_email(email)
        if user is None or user.status is UserStatus.suspended:
            return None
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

    async def reset_password(self, token: str, new_password: str) -> None:
        now = datetime.now(UTC)
        row = await self.repo.get_reset_for_update(hash_opaque_token(token))
        if row is None or row.used_at is not None or row.expires_at <= now:
            raise UnprocessableError(
                "INVALID_RESET_TOKEN", "The reset code is invalid or has expired."
            )
        user = await self.repo.get_user(row.user_id)
        if user is None or user.status is UserStatus.suspended:
            raise UnprocessableError(
                "INVALID_RESET_TOKEN", "The reset code is invalid or has expired."
            )
        user.password_hash = await hash_password_async(new_password)
        # All of them: a code from an earlier email must not work after this.
        await self.repo.use_reset_tokens(user.id, now)
        await self.repo.revoke_all_for_user(user.id, now)
        await self.session.commit()
