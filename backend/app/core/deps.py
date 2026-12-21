from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_session
from app.core.email import EmailSender
from app.core.errors import ForbiddenError, UnauthenticatedError
from app.gateway.identity import Principal, authenticator_of
from app.integrations.gateway import load_caller, user_facts
from app.modules.users.models import User, UserRole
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
    """The signed-in person, as the ORM row routes work with. The gateway checks the token and
    the live facts (suspension, a new password, an ended session) the same way for everyone."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthenticatedError()
    auth = authenticator_of(request)
    claims = auth.ring.verify(credentials.credentials)
    found = await load_caller(session, claims.sub, claims.session_id)
    if found is not None:
        request.state.user_id = found[0].id  # for the access log, even when refused below
    facts = user_facts(found[0], found[1], claims.session_id) if found else None
    request.state.principal = auth.check_user(claims, facts)
    request.state.principal_kind = "user"
    assert found is not None
    return found[0]


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_principal(request: Request, _: CurrentUser) -> Principal:
    """The signed-in person as the gateway sees it: their session and how it began."""
    principal: Principal = request.state.principal
    return principal


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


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
    """The Idempotency-Key header. Name the parameter `idempotency_key`: the header follows it."""
    return Header(
        min_length=1,
        max_length=255,
        pattern=r"^[\x21-\x7e]+$",
        description=description,
    )
