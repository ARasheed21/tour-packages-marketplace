"""Uniqueness races: the pre-check passes but the database still refuses the write."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.repository import CatalogRepository
from app.modules.users.models import User, UserRole
from tests.factories import make_user
from tests.helpers import auth_headers

CATS = "/api/v1/admin/categories"
DESTS = "/api/v1/admin/destinations"


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


@pytest.fixture
def lost_race(monkeypatch: pytest.MonkeyPatch) -> None:
    async def never(*_: object, **__: object) -> bool:
        return False

    monkeypatch.setattr(CatalogRepository, "slug_taken", never)
    monkeypatch.setattr(CatalogRepository, "category_name_taken", never)


@pytest.mark.usefixtures("lost_race")
async def test_create_slug_race_is_409(client: AsyncClient, admin: User) -> None:
    h = auth_headers(admin)
    body = {"name": "Luxor", "country_code": "EG", "slug": "my-name"}
    assert (await client.post(DESTS, headers=h, json=body)).status_code == 201
    r = await client.post(DESTS, headers=h, json={**body, "name": "Luxor 2"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "SLUG_TAKEN"


@pytest.mark.usefixtures("lost_race")
async def test_create_name_race_is_409(client: AsyncClient, admin: User) -> None:
    h = auth_headers(admin)
    assert (await client.post(CATS, headers=h, json={"name": "Diving"})).status_code == 201
    r = await client.post(CATS, headers=h, json={"name": "diving", "slug": "diving-2"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "NAME_TAKEN"


@pytest.mark.usefixtures("lost_race")
async def test_update_slug_race_is_409(client: AsyncClient, admin: User) -> None:
    h = auth_headers(admin)
    await client.post(CATS, headers=h, json={"name": "Diving"})
    other = (await client.post(CATS, headers=h, json={"name": "Hiking"})).json()
    r = await client.patch(f"{CATS}/{other['id']}", headers=h, json={"slug": "diving"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "SLUG_TAKEN"
    listed = await client.get(CATS, headers=h)
    assert listed.status_code == 200, listed.text
    still = listed.json()
    assert {c["slug"] for c in still} == {"diving", "hiking"}
