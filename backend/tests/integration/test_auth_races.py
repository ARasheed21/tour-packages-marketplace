"""Signing in while the password changes, and what password checks do to the database pool."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import security
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import new_opaque_token
from app.modules.auth import service
from app.modules.auth.models import PasswordResetToken, RefreshToken
from app.modules.auth.schemas import TravelerRegister
from app.modules.auth.service import AuthService
from app.modules.users.models import User
from tests.factories import DEFAULT_PASSWORD, make_user

Sessions = async_sessionmaker[AsyncSession]
NEW_PASSWORD = "N3w-Passw0rd!"


async def _user_with_code(sessions: Sessions) -> tuple[User, str]:
    raw, digest = new_opaque_token()
    async with sessions() as s:
        user = await make_user(s)
        expires = datetime.now(UTC) + timedelta(minutes=5)
        s.add(PasswordResetToken(user_id=user.id, token_hash=digest, expires_at=expires))
        await s.commit()
    return user, raw


async def _active_sessions(sessions: Sessions, user: User) -> int:
    stmt = select(func.count(RefreshToken.id)).where(
        RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
    )
    async with sessions() as s:
        return (await s.execute(stmt)).scalar_one()


async def test_old_password_fails_if_it_changes_during_the_check(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, code = await _user_with_code(sessions)

    async def slow_check(raw: str, hashed: str) -> bool:
        matches = security.verify_password(raw, hashed)
        async with sessions() as other:
            await AuthService(other, get_settings()).reset_password(code, NEW_PASSWORD)
        return matches

    monkeypatch.setattr(service, "verify_password_async", slow_check)
    async with sessions() as s:
        with pytest.raises(AppError) as caught:
            await AuthService(s, get_settings()).login(user.email, DEFAULT_PASSWORD)
    assert caught.value.code == "INVALID_CREDENTIALS"
    assert await _active_sessions(sessions, user) == 0


async def test_no_session_survives_a_reset_during_a_refresh(sessions: Sessions) -> None:
    for _ in range(8):
        user, code = await _user_with_code(sessions)
        async with sessions() as s:
            pair = await AuthService(s, get_settings()).login(user.email, DEFAULT_PASSWORD)

        async def refresh(raw: str = pair.refresh_raw) -> None:
            async with sessions() as s:
                try:
                    await AuthService(s, get_settings()).refresh(raw)
                except AppError as exc:
                    assert exc.code == "REFRESH_TOKEN_REUSED"

        async def reset(code: str = code) -> None:
            async with sessions() as s:
                await AuthService(s, get_settings()).reset_password(code, NEW_PASSWORD)

        async def late_refreshes() -> None:
            for _ in range(12):
                await refresh()
                await asyncio.sleep(0.01)

        await asyncio.gather(reset(), late_refreshes())
        assert await _active_sessions(sessions, user) == 0


async def test_a_code_works_once_at_the_same_moment(sessions: Sessions) -> None:
    _, code = await _user_with_code(sessions)

    async def reset(password: str) -> str:
        async with sessions() as s:
            try:
                await AuthService(s, get_settings()).reset_password(code, password)
            except AppError as exc:
                return exc.code
        return "ok"

    results = await asyncio.gather(reset("First-Passw0rd"), reset("Second-Passw0rd"))
    assert sorted(results) == ["INVALID_RESET_TOKEN", "ok"]


async def test_no_connection_is_held_while_hashing(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, code = await _user_with_code(sessions)
    async with sessions() as s:
        auth = AuthService(s, get_settings())
        held = []

        async def check(raw: str, hashed: str) -> bool:
            held.append(s.in_transaction())
            return True

        async def hash_(raw: str) -> str:
            held.append(s.in_transaction())
            return "hash"

        monkeypatch.setattr(service, "verify_password_async", check)
        monkeypatch.setattr(service, "hash_password_async", hash_)
        await auth.login(user.email, DEFAULT_PASSWORD)
        await auth.reset_password(code, NEW_PASSWORD)
        await auth.register(
            TravelerRegister(
                account_type="traveler", name="A", email="a@example.com", password=NEW_PASSWORD
            )
        )
    assert held == [False, False, False]


async def test_too_many_password_checks_at_once() -> None:
    calls = [security.hash_password_async("x" * 10) for _ in range(security.MAX_WAITING + 3)]
    results = await asyncio.gather(*calls, return_exceptions=True)
    refused = [r for r in results if isinstance(r, AppError)]
    assert [(r.code, r.status_code) for r in refused] == [("SERVER_BUSY", 503)] * 3
    assert await security.hash_password_async("works again")
