from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.contracts.audit import AuditEntry
from app.modules.audit.models import AuditEvent
from app.modules.audit.service import record
from app.modules.users.models import User, UserRole
from tests.conftest import allow_audit_changes
from tests.factories import make_provider, make_user
from tests.helpers import auth_headers

URL = "/api/v1/admin/audit-events"


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin, name="Root", email="root@example.com")


async def test_an_admin_action_shows_up(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    provider = await make_provider(db_session)
    assert provider.provider_profile is not None
    profile_id = str(provider.provider_profile.id)
    h = auth_headers(admin)
    r = await client.post(
        f"/api/v1/admin/providers/{profile_id}/suspend", headers=h | {"X-Request-ID": "req-77"}
    )
    assert r.status_code == 200
    [item] = (await client.get(URL, headers=h)).json()["items"]
    assert item["actor"] == {"id": str(admin.id), "name": "Root", "email": "root@example.com"}
    assert (item["action"], item["entity_type"]) == ("provider.suspended", "provider")
    assert (item["entity_id"], item["request_id"]) == (profile_id, "req-77")
    assert item["changes"] == {"status": ["approved", "suspended"]}
    assert (item["actor_type"], item["source"]) == ("user", "tour-marketplace")
    assert (item["reason"], item["note"]) == (None, None)
    assert item["ip_address"] == "127.0.0.1"
    assert item["created_at"]


async def test_filters_pages_and_total(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    h, other, entity = auth_headers(admin), await make_user(db_session), uuid7()
    now = datetime.now(UTC)
    await allow_audit_changes(db_session)  # to give the events a date in the past
    events: list[AuditEvent] = []
    for actor, action, kind, entity_id, age in (
        (admin.id, "tour.approved", "tour", entity, 3),
        (None, "booking.rejected", "booking", uuid7(), 2),
        (other.id, "tour.submitted", "tour", entity, 1),
        (admin.id, "settings.updated", "settings", None, 0),
    ):
        event = await record(
            db_session,
            AuditEntry(actor_id=actor, action=action, entity_type=kind, entity_id=entity_id),
        )
        event.created_at = now - timedelta(days=age)
        events.append(event)
    await db_session.flush()
    ids = [str(e.id) for e in events]

    async def listed(**params: Any) -> list[str]:
        r = await client.get(URL, headers=h, params=params)
        assert r.status_code == 200, r.text
        assert r.json()["page"]["total"] == len(r.json()["items"])
        return [i["id"] for i in r.json()["items"]]

    assert await listed() == ids[::-1]
    assert await listed(actor_id=str(admin.id)) == [ids[3], ids[0]]
    assert await listed(actor_type="system") == [ids[1]]
    assert await listed(actor_type="user") == [ids[3], ids[2], ids[0]]
    assert await listed(action="tour.approved") == [ids[0]]
    assert await listed(entity_type="tour", entity_id=str(entity)) == [ids[2], ids[0]]
    day = timedelta(days=1)
    assert await listed(created_from=(now - day * 2.5).isoformat()) == ids[:0:-1]
    window = {"created_from": now - day * 2.5, "created_to": now - day * 1.5}
    assert await listed(**{k: v.isoformat() for k, v in window.items()}) == [ids[1]]

    page = (await client.get(URL, headers=h, params={"limit": 3})).json()
    assert (len(page["items"]), page["page"]["total"]) == (3, 4)
    assert page["items"][2]["actor"] is None  # the system did it
    rest = await client.get(URL, headers=h, params={"cursor": page["page"]["next_cursor"]})
    assert [i["id"] for i in rest.json()["items"]] == [ids[0]]


@pytest.mark.parametrize(
    "params",
    [
        {"created_from": "2026-01-01T00:00:00"},  # no time zone: whose midnight is it?
        {"created_from": "yesterday"},
        {"created_from": "0001-01-01T00:00:00+14:00"},  # before the year 1 in UTC
        {"created_to": "9999-12-31T23:59:59-14:00"},
        {"action": "a\x00b"},
        {"entity_id": "7"},
        {"actor_type": "robot"},
        {"cursor": "???"},
    ],
)
async def test_invalid_filters(client: AsyncClient, admin: User, params: dict[str, str]) -> None:
    assert (await client.get(URL, headers=auth_headers(admin), params=params)).status_code == 422


async def test_an_admin_sees_the_typed_reason(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    h, user = auth_headers(admin), await make_user(db_session)
    body = {"status": "suspended", "reason": "Fake bookings"}
    r = await client.patch(f"/api/v1/admin/users/{user.id}/status", headers=h, json=body)
    assert r.status_code == 200, r.text
    [item] = (await client.get(URL, headers=h)).json()["items"]
    assert (item["note"], item["reason"], item["metadata"]) == ("Fake bookings", None, None)
    assert (await client.get(URL, headers=auth_headers(user))).status_code == 403


async def test_every_admin_list_has_a_total(client: AsyncClient, admin: User) -> None:
    for name in ("users", "providers", "tours", "bookings", "reviews", "audit-events"):
        r = await client.get(f"/api/v1/admin/{name}", headers=auth_headers(admin))
        assert r.json()["page"]["total"] == len(r.json()["items"]), name
