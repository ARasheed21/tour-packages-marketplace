from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories import make_provider, make_user
from tests.helpers import auth_headers

URL = "/api/v1/me"


async def test_get_me_returns_caller(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_user(db_session, name="Sara")
    r = await client.get(URL, headers=auth_headers(user))
    assert r.status_code == 200
    assert r.json()["id"] == str(user.id)
    assert r.json()["name"] == "Sara"
    assert r.json()["provider"] is None


async def test_get_me_includes_provider_summary(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = await make_provider(db_session, business_name="Nile Tours")
    r = await client.get(URL, headers=auth_headers(provider))
    assert r.json()["provider"]["business_name"] == "Nile Tours"


async def test_patch_me_updates_name_and_phone(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_user(db_session)
    r = await client.patch(
        URL, headers=auth_headers(user), json={"name": "  New Name ", "phone": "+201001234567"}
    )
    assert r.status_code == 200
    assert r.json()["name"] == "New Name"
    assert r.json()["phone"] == "+201001234567"


async def test_patch_me_can_clear_phone(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    await client.patch(URL, headers=auth_headers(user), json={"phone": "+201001234567"})
    r = await client.patch(URL, headers=auth_headers(user), json={"phone": None})
    assert r.json()["phone"] is None


async def test_patch_me_rejects_role(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    r = await client.patch(URL, headers=auth_headers(user), json={"role": "admin"})
    assert r.status_code == 422


async def test_patch_me_rejects_email(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    r = await client.patch(URL, headers=auth_headers(user), json={"email": "x@y.com"})
    assert r.status_code == 422


async def test_patch_me_rejects_null_name(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    r = await client.patch(URL, headers=auth_headers(user), json={"name": None})
    assert r.status_code == 422


async def test_me_requires_auth(client: AsyncClient) -> None:
    assert (await client.get(URL)).status_code == 401
    assert (await client.patch(URL, json={"name": "x"})).status_code == 401
