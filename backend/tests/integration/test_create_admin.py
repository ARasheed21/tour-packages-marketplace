from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_password
from app.modules.users.models import UserRole
from scripts.create_admin import create_admin


async def test_create_admin_creates_once(db_session: AsyncSession) -> None:
    user, created = await create_admin(db_session, "Root@Example.com", "Adm1n-Passw0rd", "Root")
    assert created
    assert user.role is UserRole.admin
    assert user.email == "root@example.com"
    assert verify_password("Adm1n-Passw0rd", user.password_hash)

    again, created_again = await create_admin(db_session, "root@example.com", "other-pass", "X")
    assert not created_again
    assert again.id == user.id


async def test_create_admin_rejects_invalid_email(db_session: AsyncSession) -> None:
    import pytest

    with pytest.raises(ValueError):
        await create_admin(db_session, "admin@", "Adm1n-Passw0rd", "Root")
