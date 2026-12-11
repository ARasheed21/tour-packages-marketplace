from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.modules.audit.models import AuditEvent
from app.modules.users.models import User, UserRole
from tests.factories import make_user
from tests.helpers import auth_headers

CATS = "/api/v1/admin/categories"
DESTS = "/api/v1/admin/destinations"


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


async def _events(session: AsyncSession, action: str) -> list[AuditEvent]:
    stmt = select(AuditEvent).where(AuditEvent.action == action)
    return list((await session.execute(stmt)).scalars())


async def test_create_category_with_auto_slug_and_audit(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    r = await client.post(CATS, headers=auth_headers(admin), json={"name": "Desert Safari"})
    assert r.status_code == 201
    body = r.json()
    assert body["slug"] == "desert-safari"
    assert body["status"] == "active"
    events = await _events(db_session, "category.created")
    assert len(events) == 1
    assert events[0].actor_id == admin.id
    assert str(events[0].entity_id) == body["id"]


async def test_explicit_slug_must_be_valid(client: AsyncClient, admin: User) -> None:
    h = auth_headers(admin)
    assert (
        await client.post(CATS, headers=h, json={"name": "A", "slug": "Bad Slug"})
    ).status_code == 422
    r = await client.post(CATS, headers=h, json={"name": "Adventure", "slug": "adv"})
    assert r.json()["slug"] == "adv"


async def test_slug_collision_is_conflict(client: AsyncClient, admin: User) -> None:
    h = auth_headers(admin)
    assert (await client.post(CATS, headers=h, json={"name": "Desert Safari"})).status_code == 201
    r = await client.post(CATS, headers=h, json={"name": "desert-safari!"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "SLUG_TAKEN"


async def test_duplicate_name_is_conflict(client: AsyncClient, admin: User) -> None:
    h = auth_headers(admin)
    await client.post(CATS, headers=h, json={"name": "Diving"})
    r = await client.post(CATS, headers=h, json={"name": "DIVING", "slug": "diving-2"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "NAME_TAKEN"


async def test_deactivate_hides_from_public_not_admin(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    h = auth_headers(admin)
    created = (await client.post(CATS, headers=h, json={"name": "Diving"})).json()
    r = await client.patch(f"{CATS}/{created['id']}", headers=h, json={"status": "inactive"})
    assert r.status_code == 200
    assert r.json()["status"] == "inactive"
    public = (await client.get("/api/v1/categories")).json()
    assert all(c["id"] != created["id"] for c in public)
    admin_list = (await client.get(CATS, headers=h)).json()
    assert any(c["id"] == created["id"] for c in admin_list)
    inactive_only = (await client.get(CATS, headers=h, params={"status": "inactive"})).json()
    assert [c["id"] for c in inactive_only] == [created["id"]]
    events = await _events(db_session, "category.updated")
    assert events[0].metadata_ == {"changes": {"status": ["active", "inactive"]}}


async def test_patch_unknown_category_is_404(client: AsyncClient, admin: User) -> None:
    r = await client.patch(f"{CATS}/{uuid7()}", headers=auth_headers(admin), json={"name": "X"})
    assert r.status_code == 404


async def test_destination_country_code_normalized(client: AsyncClient, admin: User) -> None:
    h = auth_headers(admin)
    body: dict[str, Any] = {"name": "Luxor", "country_code": "eg"}
    r = await client.post(DESTS, headers=h, json=body)
    assert r.status_code == 201
    assert r.json()["country_code"] == "EG"
    assert r.json()["slug"] == "luxor"
    bad = await client.post(DESTS, headers=h, json={"name": "Aswan", "country_code": "EGY"})
    assert bad.status_code == 422


async def test_destination_update_and_audit(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    h = auth_headers(admin)
    d = (await client.post(DESTS, headers=h, json={"name": "Luxor", "country_code": "EG"})).json()
    r = await client.patch(f"{DESTS}/{d['id']}", headers=h, json={"description": "Valley of Kings"})
    assert r.status_code == 200
    assert r.json()["description"] == "Valley of Kings"
    assert len(await _events(db_session, "destination.created")) == 1
    assert len(await _events(db_session, "destination.updated")) == 1


async def test_non_admin_cannot_manage_catalog(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    traveler = await make_user(db_session)
    r = await client.post(CATS, headers=auth_headers(traveler), json={"name": "X"})
    assert r.status_code == 403
    assert (await client.post(CATS, json={"name": "X"})).status_code == 401


async def test_patch_null_name_is_field_error(client: AsyncClient, admin: User) -> None:
    h = auth_headers(admin)
    c = (await client.post(CATS, headers=h, json={"name": "Diving"})).json()
    r = await client.patch(f"{CATS}/{c['id']}", headers=h, json={"name": None})
    assert r.status_code == 422
    assert r.json()["error"]["details"][0]["field"] == "name"
    cleared = await client.patch(f"{CATS}/{c['id']}", headers=h, json={"description": None})
    assert cleared.status_code == 200
