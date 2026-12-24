from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import verify_password
from app.modules.auth.models import PasswordResetToken, UserIdentity
from app.modules.auth.repository import AuthRepository
from app.modules.users.models import UserRole
from scripts.create_admin import _run, create_admin
from tests.factories import make_user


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


async def test_reset_password_leaves_no_other_way_in(db_session: AsyncSession) -> None:
    user, _ = await create_admin(db_session, "root@example.com", "first-Passw0rd", "Root")
    now = datetime.now(UTC)
    db_session.add(
        UserIdentity(user_id=user.id, provider="google", subject="s", email_at_link=user.email)
    )
    db_session.add(
        PasswordResetToken(user_id=user.id, token_hash="h", expires_at=now + timedelta(minutes=9))
    )
    await db_session.flush()
    await create_admin(db_session, user.email, "second-Passw0rd", "Root", reset_password=True)
    repo = AuthRepository(db_session)
    assert await repo.identities_of(user.id) == []
    assert await repo.owner_of_usable_reset("h", now) is None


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


async def test_an_account_that_is_not_an_admin_is_no_success(db_session: AsyncSession) -> None:
    """Anyone can register the address first. The start must not call that account the admin."""
    traveler = await make_user(db_session)
    with pytest.raises(ValueError, match="not an admin"):
        await create_admin(db_session, traveler.email, "Adm1n-Passw0rd", "Root")
    assert traveler.role is UserRole.traveler


@pytest.mark.parametrize("environment", ["staging", "production"])
async def test_the_example_password_is_refused_when_hosted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], environment: str
) -> None:
    hosted = get_settings().model_copy(update={"environment": environment})
    monkeypatch.setattr("app.core.config.get_settings", lambda: hosted)
    monkeypatch.setenv("ADMIN_EMAIL", "root@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "change-me-please")
    assert await _run() == 2
    assert "example value" in capsys.readouterr().err
