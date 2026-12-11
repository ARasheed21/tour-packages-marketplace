from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_opaque_token
from app.modules.auth.models import RefreshToken
from app.modules.users.models import ApprovalStatus, UserStatus
from tests.factories import DEFAULT_PASSWORD, make_provider, make_user
from tests.helpers import refresh_cookie_from

URL = "/api/v1/auth/login"


async def test_successful_login_returns_token_and_cookie(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_user(db_session, email="sara@example.com")
    r = await client.post(URL, json={"email": "sara@example.com", "password": DEFAULT_PASSWORD})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["access_token"]
    assert body["user"]["id"] == str(user.id)

    set_cookie = r.headers["set-cookie"]
    lowered = set_cookie.lower()
    assert "httponly" in lowered
    assert "path=/api/v1/auth" in lowered
    assert "samesite=lax" in lowered
    assert "secure" in lowered
    raw = refresh_cookie_from(set_cookie)
    rows = (await db_session.execute(select(RefreshToken))).scalars().all()
    assert len(rows) == 1
    assert rows[0].token_hash == hash_opaque_token(raw)
    assert rows[0].user_id == user.id


async def test_login_is_case_insensitive_on_email(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await make_user(db_session, email="sara@example.com")
    r = await client.post(URL, json={"email": "SARA@Example.com", "password": DEFAULT_PASSWORD})
    assert r.status_code == 200


async def test_wrong_password_and_unknown_email_look_the_same(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await make_user(db_session, email="sara@example.com")
    wrong = await client.post(URL, json={"email": "sara@example.com", "password": "nope-nope"})
    unknown = await client.post(URL, json={"email": "ghost@example.com", "password": "nope-nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["code"] == unknown.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


async def test_suspended_user_cannot_login(client: AsyncClient, db_session: AsyncSession) -> None:
    await make_user(db_session, email="sara@example.com", status=UserStatus.suspended)
    r = await client.post(URL, json={"email": "sara@example.com", "password": DEFAULT_PASSWORD})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ACCOUNT_SUSPENDED"


async def test_pending_provider_can_login(client: AsyncClient, db_session: AsyncSession) -> None:
    await make_provider(
        db_session, email="nile@example.com", approval_status=ApprovalStatus.pending
    )
    r = await client.post(URL, json={"email": "nile@example.com", "password": DEFAULT_PASSWORD})
    assert r.status_code == 200
    assert r.json()["user"]["provider"]["approval_status"] == "pending"
