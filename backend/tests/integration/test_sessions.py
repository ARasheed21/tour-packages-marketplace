"""Sign-in sessions (GW§7.3): every sign-in is a session; ending one stops it at once."""

from datetime import timedelta
from typing import Any

from httpx import AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import AuthSession, RefreshToken
from app.modules.users.models import User, UserRole
from tests.factories import DEFAULT_PASSWORD, make_user
from tests.helpers import auth_headers, refresh_cookie_from

SESSIONS = "/api/v1/auth/sessions"
CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537"


async def login(client: AsyncClient, user: User, agent: str = CHROME) -> dict[str, Any]:
    client.cookies.clear()
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": DEFAULT_PASSWORD},
        headers={"User-Agent": agent},
    )
    assert r.status_code == 200, r.text
    return {
        "headers": {"Authorization": f"Bearer {r.json()['access_token']}"},
        "refresh": refresh_cookie_from(r.headers["set-cookie"]),
    }


async def refresh(client: AsyncClient, raw: str) -> Response:
    client.cookies.clear()
    return await client.post("/api/v1/auth/refresh", headers={"Cookie": f"refresh_token={raw}"})


async def test_a_sign_in_is_a_session_and_the_list_marks_this_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_user(db_session)
    phone = await login(client, user, "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1) Safari/604.1")
    laptop = await login(client, user)
    r = await client.get(SESSIONS, headers=laptop["headers"])
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 2
    current = [i for i in items if i["current"]]
    assert len(current) == 1
    assert current[0]["user_agent_summary"] == "Chrome on Windows"
    assert current[0]["auth_method"] == "password"
    assert current[0]["ip_prefix"] == "127.0.0.0/24"
    assert {i["user_agent_summary"] for i in items} == {"Chrome on Windows", "Safari on iOS"}
    created = utc_now()
    row = (
        await db_session.scalars(select(AuthSession).where(AuthSession.user_id == user.id))
    ).first()
    assert row is not None
    assert row.expires_at - row.created_at == timedelta(days=90)
    assert abs((row.created_at - created).total_seconds()) < 60
    assert phone


async def test_ending_a_session_stops_its_access_and_refresh_at_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_user(db_session)
    phone = await login(client, user)
    laptop = await login(client, user)
    items = (await client.get(SESSIONS, headers=laptop["headers"])).json()["items"]
    phone_id = next(i["id"] for i in items if not i["current"])

    r = await client.delete(f"{SESSIONS}/{phone_id}", headers=laptop["headers"])
    assert r.status_code == 204
    assert "set-cookie" not in r.headers  # not this browser's session
    r = await client.get("/api/v1/me", headers=phone["headers"])
    assert (r.status_code, r.json()["error"]["code"]) == (401, "SESSION_ENDED")
    assert (await refresh(client, phone["refresh"])).status_code == 401
    assert (await client.get("/api/v1/me", headers=laptop["headers"])).status_code == 200
    r = await client.delete(f"{SESSIONS}/{phone_id}", headers=laptop["headers"])
    assert r.status_code == 404  # already ended
    actions = (await db_session.scalars(select(AuditEvent.action))).all()
    assert "user.session_ended" in actions


async def test_ending_this_session_clears_the_cookie(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_user(db_session)
    me = await login(client, user)
    items = (await client.get(SESSIONS, headers=me["headers"])).json()["items"]
    r = await client.delete(f"{SESSIONS}/{items[0]['id']}", headers=me["headers"])
    assert r.status_code == 204
    assert (
        "refresh_token=" in r.headers["set-cookie"]
        and "max-age=0" in r.headers["set-cookie"].lower()
    )


async def test_sessions_of_others_do_not_exist(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    mine, theirs = await make_user(db_session), await make_user(db_session)
    me = await login(client, mine)
    them = await login(client, theirs)
    their_id = (await client.get(SESSIONS, headers=them["headers"])).json()["items"][0]["id"]
    r = await client.delete(f"{SESSIONS}/{their_id}", headers=me["headers"])
    assert r.status_code == 404
    assert (await client.get("/api/v1/me", headers=them["headers"])).status_code == 200


async def test_end_others_keeps_this_one(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    others = [await login(client, user) for _ in range(2)]
    me = await login(client, user)
    r = await client.post(f"{SESSIONS}/end-others", headers=me["headers"])
    assert r.json() == {"ended": 2}
    for other in others:
        assert (await client.get("/api/v1/me", headers=other["headers"])).status_code == 401
    items = (await client.get(SESSIONS, headers=me["headers"])).json()["items"]
    assert [i["current"] for i in items] == [True]


async def test_refresh_keeps_the_session_and_counts_its_use(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_user(db_session)
    me = await login(client, user)
    before = (await client.get(SESSIONS, headers=me["headers"])).json()["items"][0]
    r = await refresh(client, me["refresh"])
    assert r.status_code == 200
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    after = (await client.get(SESSIONS, headers=headers)).json()["items"]
    assert [a["id"] for a in after] == [before["id"]]
    assert after[0]["current"] and after[0]["last_used_at"] >= before["last_used_at"]


async def test_a_session_ends_90_days_after_it_began(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_user(db_session)
    me = await login(client, user)
    await db_session.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user.id)
        .values(expires_at=utc_now() - timedelta(seconds=1))
    )
    r = await refresh(client, me["refresh"])
    assert (r.status_code, r.json()["error"]["code"]) == (401, "SESSION_ENDED")
    r = await client.get("/api/v1/me", headers=me["headers"])
    assert r.json()["error"]["code"] == "SESSION_ENDED"


async def test_a_family_from_the_previous_version_gets_its_session_on_refresh(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """While a deploy runs, the old version may still sign people in without a session row."""
    user = await make_user(db_session)
    me = await login(client, user)
    await db_session.execute(AuthSession.__table__.delete())
    r = await refresh(client, me["refresh"])
    assert r.status_code == 200
    family = (await db_session.scalars(select(RefreshToken.family_id))).first()
    assert await db_session.get(AuthSession, family) is not None


async def test_admins_can_sign_an_account_out_everywhere(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_user(db_session)
    admin = await make_user(db_session, role=UserRole.admin)
    me = await login(client, user)
    r = await client.post(
        f"/api/v1/admin/users/{user.id}/end-sessions", headers=auth_headers(admin)
    )
    assert r.status_code == 204
    assert (await client.get("/api/v1/me", headers=me["headers"])).status_code == 401
    assert (await refresh(client, me["refresh"])).status_code == 401
    r = await client.post(
        f"/api/v1/admin/users/{admin.id}x/end-sessions", headers=auth_headers(admin)
    )
    assert r.status_code == 422
