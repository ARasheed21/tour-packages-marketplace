from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_session
from app.core.email import EmailSender
from app.core.errors import ForbiddenError, UnauthenticatedError
from app.core.security import decode_access_token
from app.modules.users.models import User, UserRole, UserStatus
from app.modules.users.policies import require_approved

_bearer = HTTPBearer(auto_error=False)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


def get_email_sender(request: Request) -> EmailSender:
    sender: EmailSender = request.app.state.email_sender
    return sender


EmailSenderDep = Annotated[EmailSender, Depends(get_email_sender)]


async def get_current_user(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthenticatedError()
    claims = decode_access_token(credentials.credentials, settings)
    user = await session.get(User, claims.sub)
    if user is None:
        raise UnauthenticatedError()
    request.state.user_id = user.id  # for the access log
    if user.status is UserStatus.suspended:
        raise ForbiddenError("ACCOUNT_SUSPENDED", "This account is suspended.")
    if claims.ver != user.token_version:  # a new password or a suspension ended this session
        raise UnauthenticatedError()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: UserRole) -> Callable[[User], Awaitable[User]]:
    async def _guard(user: CurrentUser) -> User:
        if user.role not in roles:
            raise ForbiddenError()
        return user

    return _guard


AdminUser = Annotated[User, Depends(require_roles(UserRole.admin))]
TravelerUser = Annotated[User, Depends(require_roles(UserRole.traveler))]
ProviderUser = Annotated[User, Depends(require_roles(UserRole.provider))]


async def get_approved_provider(user: ProviderUser) -> User:
    """A provider whose profile is approved; the gate for tour and booking actions."""
    profile = user.provider_profile
    require_approved(profile.approval_status if profile else None)
    return user


ApprovedProvider = Annotated[User, Depends(get_approved_provider)]


def idempotency_header(description: str) -> Any:
    """The Idempotency-Key header, for `Annotated[str | None, idempotency_header(...)]`."""
    return Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=255,
        pattern=r"^[\x21-\x7e]+$",
        description=description,
    )
