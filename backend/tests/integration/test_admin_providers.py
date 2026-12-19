import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.modules.audit.models import AuditEvent
from app.modules.users.models import ApprovalStatus, User, UserRole
from tests.factories import make_provider, make_user
from tests.helpers import auth_headers

BASE = "/api/v1/admin/providers"


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


def _pid(user: User) -> str:
    assert user.provider_profile is not None
    return str(user.provider_profile.id)


async def test_approve_pending_provider(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    p = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    r = await client.post(f"{BASE}/{_pid(p)}/approve", headers=auth_headers(admin))
    assert r.status_code == 200
    assert r.json()["approval_status"] == "approved"
    assert r.json()["user"]["email"] == p.email
    event = (
        await db_session.execute(select(AuditEvent).where(AuditEvent.action == "provider.approved"))
    ).scalar_one()
    assert event.actor_id == admin.id
    assert event.changes == {"status": ["pending", "approved"]}

    again = await client.post(f"{BASE}/{_pid(p)}/approve", headers=auth_headers(admin))
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "INVALID_STATE_TRANSITION"


async def test_reject_requires_reason(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    p = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    h = auth_headers(admin)
    assert (await client.post(f"{BASE}/{_pid(p)}/reject", headers=h)).status_code == 422
    blank = await client.post(f"{BASE}/{_pid(p)}/reject", headers=h, json={"reason": "   "})
    assert blank.status_code == 422
    r = await client.post(f"{BASE}/{_pid(p)}/reject", headers=h, json={"reason": "No license"})
    assert r.status_code == 200
    assert r.json()["approval_status"] == "rejected"
    assert r.json()["rejection_reason"] == "No license"
    event = (
        await db_session.execute(select(AuditEvent).where(AuditEvent.action == "provider.rejected"))
    ).scalar_one()
    assert event.changes == {"status": ["pending", "rejected"]}
    assert (event.note, event.reason) == ("No license", None)


async def test_suspend_and_reinstate(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    h = auth_headers(admin)
    approved = await make_provider(db_session)
    pending = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    r = await client.post(f"{BASE}/{_pid(approved)}/suspend", headers=h)
    assert r.json()["approval_status"] == "suspended"
    assert (await client.post(f"{BASE}/{_pid(pending)}/suspend", headers=h)).status_code == 409
    back = await client.post(f"{BASE}/{_pid(approved)}/approve", headers=h)
    assert back.json()["approval_status"] == "approved"


async def test_unknown_provider_is_404(client: AsyncClient, admin: User) -> None:
    r = await client.post(f"{BASE}/{uuid7()}/approve", headers=auth_headers(admin))
    assert r.status_code == 404


async def test_list_paginates_without_gaps(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    created = [await make_provider(db_session) for _ in range(25)]
    h = auth_headers(admin)
    seen: list[str] = []
    cursor: str | None = None
    pages = 0
    for _ in range(10):  # bounded: a broken cursor must fail, not hang
        params: dict[str, str | int] = {"limit": 10}
        if cursor:
            params["cursor"] = cursor
        body = (await client.get(BASE, headers=h, params=params)).json()
        pages += 1
        seen += [item["id"] for item in body["items"]]
        cursor = body["page"]["next_cursor"]
        assert body["page"]["prev_cursor"] is None
        if cursor is None:
            break
    else:
        pytest.fail("pagination never ended")
    assert pages == 3
    assert len(seen) == len(set(seen)) == 25
    assert set(seen) == {_pid(u) for u in created}
    assert seen == sorted(seen, reverse=True)  # newest first


async def test_list_filters_by_status(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    await make_provider(db_session)
    pending = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    body = (
        await client.get(BASE, headers=auth_headers(admin), params={"approval_status": "pending"})
    ).json()
    assert [i["id"] for i in body["items"]] == [_pid(pending)]


async def test_list_rejects_garbage_cursor(client: AsyncClient, admin: User) -> None:
    r = await client.get(BASE, headers=auth_headers(admin), params={"cursor": "%%%garbage"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVALID_CURSOR"


async def test_list_rejects_cursor_without_id(client: AsyncClient, admin: User) -> None:
    from app.core.pagination import encode_cursor

    r = await client.get(
        BASE, headers=auth_headers(admin), params={"cursor": encode_cursor({"x": 1})}
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVALID_CURSOR"


async def test_get_one_provider(client: AsyncClient, db_session: AsyncSession, admin: User) -> None:
    p = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    h = auth_headers(admin)
    r = await client.get(f"{BASE}/{_pid(p)}", headers=h)
    assert r.status_code == 200
    assert (r.json()["id"], r.json()["approval_status"]) == (_pid(p), "pending")
    assert r.json()["user"]["id"] == str(p.id)
    assert (await client.get(f"{BASE}/{uuid7()}", headers=h)).status_code == 404


async def test_search_by_business_name_or_account(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    nile = await make_provider(db_session, business_name="Nile 100% Trips", email="omar@nile.test")
    await make_provider(db_session, business_name="Desert Tours")
    h = auth_headers(admin)

    async def found(**params: str) -> tuple[list[str], int]:
        body = (await client.get(BASE, headers=h, params=params)).json()
        return [i["id"] for i in body["items"]], body["page"]["total"]

    assert await found(q="nile 100%") == ([_pid(nile)], 1)
    assert await found(q="OMAR@nile") == ([_pid(nile)], 1)
    assert await found(q="nile", approval_status="pending") == ([], 0)
    assert (await found(q=" "))[1] == 2
    assert (await client.get(BASE, headers=h, params={"q": "a\x00"})).status_code == 422
