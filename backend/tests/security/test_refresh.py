from datetime import UTC, datetime, timedelta

from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import create_access_token, hash_opaque_token
from app.modules.auth.models import RefreshToken
from app.modules.users.models import User, UserStatus
from tests.factories import DEFAULT_PASSWORD, make_user
from tests.helpers import refresh_cookie_from

REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"


async def _post(client: AsyncClient, url: str, raw: str | None) -> Response:
    client.cookies.clear()
    headers = {"Cookie": f"refresh_token={raw}"} if raw is not None else {}
    return await client.post(url, headers=headers)


async def _login(client: AsyncClient, db_session: AsyncSession) -> str:
    await make_user(db_session, email="sara@example.com")
    r = await client.post(
        "/api/v1/auth/login", json={"email": "sara@example.com", "password": DEFAULT_PASSWORD}
    )
    assert r.status_code == 200
    return refresh_cookie_from(r.headers["set-cookie"])


async def _row(db_session: AsyncSession, raw: str) -> RefreshToken:
    stmt = select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(raw))
    row = (await db_session.execute(stmt)).scalar_one()
    await db_session.refresh(row)
    return row


async def test_refresh_rotates_token(client: AsyncClient, db_session: AsyncSession) -> None:
    old = await _login(client, db_session)
    r = await _post(client, REFRESH, old)
    assert r.status_code == 200
    assert r.json()["access_token"]
    new = refresh_cookie_from(r.headers["set-cookie"])
    assert new != old
    old_row, new_row = await _row(db_session, old), await _row(db_session, new)
    assert old_row.revoked_at is not None
    assert old_row.replaced_by_id == new_row.id
    assert new_row.family_id == old_row.family_id
    assert new_row.revoked_at is None


async def test_reusing_rotated_token_revokes_family(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    old = await _login(client, db_session)
    new = refresh_cookie_from((await _post(client, REFRESH, old)).headers["set-cookie"])
    old_row = await _row(db_session, old)
    old_row.revoked_at = datetime.now(UTC) - timedelta(minutes=1)  # well past the race grace
    await db_session.flush()
    reuse = await _post(client, REFRESH, old)
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "REFRESH_TOKEN_REUSED"
    assert (await _post(client, REFRESH, new)).status_code == 401


async def test_missing_cookie_is_401(client: AsyncClient) -> None:
    r = await _post(client, REFRESH, None)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_access_token_as_refresh_cookie_is_401(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_user(db_session)
    access = create_access_token(user.id, user.role, settings=get_settings())
    r = await _post(client, REFRESH, access)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_expired_refresh_token_is_401(client: AsyncClient, db_session: AsyncSession) -> None:
    raw = await _login(client, db_session)
    row = await _row(db_session, raw)
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.flush()
    assert (await _post(client, REFRESH, raw)).status_code == 401


async def test_suspended_user_cannot_refresh(client: AsyncClient, db_session: AsyncSession) -> None:
    raw = await _login(client, db_session)
    row = await _row(db_session, raw)
    u = await db_session.get(User, row.user_id)
    assert u is not None
    u.status = UserStatus.suspended
    await db_session.flush()
    r = await _post(client, REFRESH, raw)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ACCOUNT_SUSPENDED"


async def test_logout_clears_cookie_and_revokes(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    raw = await _login(client, db_session)
    r = await _post(client, LOGOUT, raw)
    assert r.status_code == 204
    set_cookie = r.headers["set-cookie"].lower()
    assert "max-age=0" in set_cookie
    assert "path=/api/v1/auth" in set_cookie
    assert (await _post(client, REFRESH, raw)).status_code == 401


async def test_logout_without_cookie_is_204(client: AsyncClient) -> None:
    assert (await _post(client, LOGOUT, None)).status_code == 204


async def test_concurrent_refresh_within_grace_is_not_theft(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Two tabs refreshing with the same cookie at once must not log the user out."""
    old = await _login(client, db_session)
    first = await _post(client, REFRESH, old)
    second = await _post(client, REFRESH, old)
    assert first.status_code == 200
    assert second.status_code == 200
    a = refresh_cookie_from(first.headers["set-cookie"])
    b = refresh_cookie_from(second.headers["set-cookie"])
    assert (await _post(client, REFRESH, a)).status_code == 200
    assert (await _post(client, REFRESH, b)).status_code == 200


async def test_rotated_token_is_useless_after_logout(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    old = await _login(client, db_session)
    new = refresh_cookie_from((await _post(client, REFRESH, old)).headers["set-cookie"])
    assert (await _post(client, LOGOUT, new)).status_code == 204
    # Still within the grace for simultaneous refreshes, but the session is over.
    assert (await _post(client, REFRESH, old)).status_code == 401
