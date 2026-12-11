import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import ApprovalStatus, UserRole, UserStatus
from tests.factories import make_provider, make_user


async def test_email_unique_case_insensitive(db_session: AsyncSession) -> None:
    await make_user(db_session, email="a@x.com")
    with pytest.raises(IntegrityError):
        await make_user(db_session, email="A@X.com")


async def test_user_defaults(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    assert user.role is UserRole.traveler
    assert user.status is UserStatus.active
    assert user.created_at.tzinfo is not None


async def test_provider_has_profile(db_session: AsyncSession) -> None:
    user = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    assert user.role is UserRole.provider
    assert user.provider_profile is not None
    assert user.provider_profile.approval_status is ApprovalStatus.pending
