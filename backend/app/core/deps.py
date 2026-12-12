from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_session
from app.core.email import EmailSender
from app.core.errors import ForbiddenError, UnauthenticatedError
from app.core.security import decode_access_token
from app.modules.users.models import ApprovalStatus, User, UserRole, UserStatus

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
    if user.status is UserStatus.suspended:
        raise ForbiddenError("ACCOUNT_SUSPENDED", "This account is suspended.")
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
    status = profile.approval_status if profile else None
    if status is ApprovalStatus.suspended:
        raise ForbiddenError("PROVIDER_SUSPENDED", "This provider account is suspended.")
    if status is not ApprovalStatus.approved:
        raise ForbiddenError(
            "PROVIDER_NOT_APPROVED", "The provider account has not been approved yet."
        )
    return user


ApprovedProvider = Annotated[User, Depends(get_approved_provider)]
