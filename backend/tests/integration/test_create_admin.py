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


async def test_existing_admin_password_unchanged_by_default(db_session: AsyncSession) -> None:
    await create_admin(db_session, "root@example.com", "first-Passw0rd", "Root")
    user, created = await create_admin(db_session, "root@example.com", "second-Passw0rd", "Root")
    assert not created
    assert verify_password("first-Passw0rd", user.password_hash)


async def test_reset_password_updates_existing_admin(db_session: AsyncSession) -> None:
    await create_admin(db_session, "root@example.com", "first-Passw0rd", "Root")
    user, created = await create_admin(
        db_session, "ROOT@example.com", "second-Passw0rd", "Root", reset_password=True
    )
    assert not created
    assert verify_password("second-Passw0rd", user.password_hash)


async def test_reset_password_refuses_non_admin(db_session: AsyncSession) -> None:
    import pytest

    from tests.factories import make_user

    traveler = await make_user(db_session, email="t@example.com")
    with pytest.raises(ValueError, match="not an admin"):
        await create_admin(db_session, "t@example.com", "new-Passw0rd", "X", reset_password=True)
    assert traveler.role is UserRole.traveler


def test_cli_flag_parsing() -> None:
    from scripts.create_admin import wants_reset

    assert wants_reset(["--reset-password"])
    assert not wants_reset([])
