from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.security import hash_password
from app.modules.users.models import ApprovalStatus, ProviderProfile, User, UserRole, UserStatus

DEFAULT_PASSWORD = "Passw0rd!"
_HASH_CACHE: dict[str, str] = {}


def _hash(raw: str) -> str:
    if raw not in _HASH_CACHE:
        _HASH_CACHE[raw] = hash_password(raw)
    return _HASH_CACHE[raw]


async def make_user(
    session: AsyncSession,
    *,
    role: UserRole = UserRole.traveler,
    status: UserStatus = UserStatus.active,
    email: str | None = None,
    password: str = DEFAULT_PASSWORD,
    name: str = "Test User",
) -> User:
    user = User(
        name=name,
        email=email or f"user-{uuid7().hex[-12:]}@example.com",
        password_hash=_hash(password),
        role=role,
        status=status,
    )
    session.add(user)
    await session.flush()
    await session.refresh(user)
    return user


async def make_provider(
    session: AsyncSession,
    *,
    approval_status: ApprovalStatus = ApprovalStatus.approved,
    email: str | None = None,
    business_name: str = "Test Tours Co",
) -> User:
    user = await make_user(session, role=UserRole.provider, email=email)
    session.add(
        ProviderProfile(
            user_id=user.id, business_name=business_name, approval_status=approval_status
        )
    )
    await session.flush()
    await session.refresh(user, ["provider_profile"])
    return user
