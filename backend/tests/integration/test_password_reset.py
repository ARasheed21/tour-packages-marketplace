from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import PasswordResetToken
from app.modules.users.models import UserStatus
from tests.factories import DEFAULT_PASSWORD, make_user
from tests.helpers import refresh_cookie_from

FORGOT = "/api/v1/auth/forgot-password"
RESET = "/api/v1/auth/reset-password"
LOGIN = "/api/v1/auth/login"
NEW_PASSWORD = "N3w-Passw0rd!"


def _code(outbox: list[tuple[str, str, str]]) -> str:
    return outbox[-1][2].rsplit(" ", 1)[-1]


async def test_forgot_for_existing_email_sends_code(
    client: AsyncClient, db_session: AsyncSession, outbox: list[tuple[str, str, str]]
) -> None:
    await make_user(db_session, email="sara@example.com")
    r = await client.post(FORGOT, json={"email": "Sara@example.com"})
    assert r.status_code == 202
    assert r.json() == {"status": "accepted"}
    assert len(outbox) == 1
    assert outbox[0][0] == "sara@example.com"


async def test_forgot_for_unknown_email_looks_identical(
    client: AsyncClient, outbox: list[tuple[str, str, str]]
) -> None:
    r = await client.post(FORGOT, json={"email": "ghost@example.com"})
    assert r.status_code == 202
    assert r.json() == {"status": "accepted"}
    assert outbox == []


async def test_reset_changes_password_and_revokes_sessions(
    client: AsyncClient, db_session: AsyncSession, outbox: list[tuple[str, str, str]]
) -> None:
    await make_user(db_session, email="sara@example.com")
    login = await client.post(
        LOGIN, json={"email": "sara@example.com", "password": DEFAULT_PASSWORD}
    )
    old_refresh = refresh_cookie_from(login.headers["set-cookie"])

    await client.post(FORGOT, json={"email": "sara@example.com"})
    r = await client.post(RESET, json={"token": _code(outbox), "new_password": NEW_PASSWORD})
    assert r.status_code == 204

    ok = await client.post(LOGIN, json={"email": "sara@example.com", "password": NEW_PASSWORD})
    assert ok.status_code == 200
    old = await client.post(LOGIN, json={"email": "sara@example.com", "password": DEFAULT_PASSWORD})
    assert old.status_code == 401
    client.cookies.clear()
    refreshed = await client.post(
        "/api/v1/auth/refresh", headers={"Cookie": f"refresh_token={old_refresh}"}
    )
    assert refreshed.status_code == 401


async def test_reset_code_is_single_use(
    client: AsyncClient, db_session: AsyncSession, outbox: list[tuple[str, str, str]]
) -> None:
    await make_user(db_session, email="sara@example.com")
    await client.post(FORGOT, json={"email": "sara@example.com"})
    code = _code(outbox)
    assert (
        await client.post(RESET, json={"token": code, "new_password": NEW_PASSWORD})
    ).status_code == 204
    again = await client.post(RESET, json={"token": code, "new_password": "Other-Passw0rd"})
    assert again.status_code == 422
    assert again.json()["error"]["code"] == "INVALID_RESET_TOKEN"


async def test_expired_reset_code_is_rejected(
    client: AsyncClient, db_session: AsyncSession, outbox: list[tuple[str, str, str]]
) -> None:
    await make_user(db_session, email="sara@example.com")
    await client.post(FORGOT, json={"email": "sara@example.com"})
    row = (await db_session.execute(select(PasswordResetToken))).scalar_one()
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.flush()
    r = await client.post(RESET, json={"token": _code(outbox), "new_password": NEW_PASSWORD})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVALID_RESET_TOKEN"


async def test_reset_with_unknown_code_is_rejected(client: AsyncClient) -> None:
    r = await client.post(RESET, json={"token": "nope", "new_password": NEW_PASSWORD})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVALID_RESET_TOKEN"


async def test_reset_enforces_password_length(client: AsyncClient) -> None:
    r = await client.post(RESET, json={"token": "x", "new_password": "short"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_reset_rejected_for_suspended_user(
    client: AsyncClient, db_session: AsyncSession, outbox: list[tuple[str, str, str]]
) -> None:
    user = await make_user(db_session, email="sara@example.com")
    await client.post(FORGOT, json={"email": "sara@example.com"})
    user.status = UserStatus.suspended
    await db_session.flush()
    r = await client.post(RESET, json={"token": _code(outbox), "new_password": NEW_PASSWORD})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVALID_RESET_TOKEN"


async def test_using_a_code_ends_the_earlier_ones(
    client: AsyncClient, db_session: AsyncSession, outbox: list[tuple[str, str, str]]
) -> None:
    await make_user(db_session, email="sara@example.com")
    await client.post(FORGOT, json={"email": "sara@example.com"})
    first = _code(outbox)
    await client.post(FORGOT, json={"email": "sara@example.com"})
    r = await client.post(RESET, json={"token": _code(outbox), "new_password": NEW_PASSWORD})
    assert r.status_code == 204
    r = await client.post(RESET, json={"token": first, "new_password": "0ther-Passw0rd!"})
    assert r.json()["error"]["code"] == "INVALID_RESET_TOKEN"


async def test_email_service_down_is_not_visible(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession
) -> None:
    class Broken:
        async def send(self, to: str, subject: str, body: str) -> None:
            raise OSError("no network")

    app.state.email_sender = Broken()
    await make_user(db_session, email="sara@example.com")
    r = await client.post(FORGOT, json={"email": "sara@example.com"})
    assert (r.status_code, r.json()) == (202, {"status": "accepted"})


async def _ask(app: FastAPI, email: str) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post(FORGOT, json={"email": email})
    assert (r.status_code, r.json()) == (202, {"status": "accepted"})


async def test_one_account_gets_a_few_reset_emails_a_day(
    app: FastAPI, db_session: AsyncSession, outbox: list[tuple[str, str, str]]
) -> None:
    app.state.settings = app.state.settings.model_copy(update={"reset_email_account_daily_cap": 2})
    await make_user(db_session, email="sara@example.com")
    await make_user(db_session, email="omar@example.com")
    for _ in range(4):
        await _ask(app, "sara@example.com")
    await _ask(app, "omar@example.com")
    assert [to for to, *_ in outbox] == ["sara@example.com"] * 2 + ["omar@example.com"]


async def test_everybody_together_cannot_use_up_the_days_emails(
    app: FastAPI, db_session: AsyncSession, outbox: list[tuple[str, str, str]]
) -> None:
    app.state.settings = app.state.settings.model_copy(update={"reset_email_daily_cap": 3})
    app.state.error_alerts.to = "owner@example.com"
    for i in range(5):
        await make_user(db_session, email=f"user{i}@example.com")
        await _ask(app, f"user{i}@example.com")
    await _ask(app, "ghost@example.com")  # no account: no email, and not counted
    # Three codes, then one alert however many more ask.
    assert [to for to, *_ in outbox] == [
        *(f"user{i}@example.com" for i in range(3)),
        "owner@example.com",
    ]
    assert "daily limit" in outbox[-1][1]

    await db_session.execute(
        update(PasswordResetToken).values(created_at=datetime.now(UTC) - timedelta(hours=25))
    )
    await db_session.commit()
    await _ask(app, "user4@example.com")
    assert outbox[-1][0] == "user4@example.com"
