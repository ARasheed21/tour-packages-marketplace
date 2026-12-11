import pytest
from fastapi import Depends, FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, require_roles
from app.modules.users.models import UserRole, UserStatus
from tests.factories import make_user
from tests.helpers import auth_headers


@pytest.fixture
def app_with_protected_routes(app: FastAPI) -> FastAPI:
    @app.get("/_test/whoami")
    async def whoami(user: CurrentUser) -> dict[str, str]:
        return {"id": str(user.id)}

    @app.get("/_test/admin-only", dependencies=[Depends(require_roles(UserRole.admin))])
    async def admin_only() -> dict[str, bool]:
        return {"ok": True}

    return app


async def test_valid_token_resolves_user(
    client: AsyncClient, db_session: AsyncSession, app_with_protected_routes: FastAPI
) -> None:
    user = await make_user(db_session)
    r = await client.get("/_test/whoami", headers=auth_headers(user))
    assert r.status_code == 200
    assert r.json() == {"id": str(user.id)}


async def test_suspended_user_with_valid_token_is_rejected(
    client: AsyncClient, db_session: AsyncSession, app_with_protected_routes: FastAPI
) -> None:
    user = await make_user(db_session)
    headers = auth_headers(user)
    user.status = UserStatus.suspended
    await db_session.flush()
    r = await client.get("/_test/whoami", headers=headers)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ACCOUNT_SUSPENDED"


async def test_missing_bearer_is_401(
    client: AsyncClient, app_with_protected_routes: FastAPI
) -> None:
    r = await client.get("/_test/whoami")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_token_for_deleted_user_is_401(
    client: AsyncClient, db_session: AsyncSession, app_with_protected_routes: FastAPI
) -> None:
    user = await make_user(db_session)
    headers = auth_headers(user)
    await db_session.delete(user)
    await db_session.flush()
    r = await client.get("/_test/whoami", headers=headers)
    assert r.status_code == 401


async def test_role_guard_rejects_other_roles(
    client: AsyncClient, db_session: AsyncSession, app_with_protected_routes: FastAPI
) -> None:
    traveler = await make_user(db_session)
    admin = await make_user(db_session, role=UserRole.admin)
    assert (
        await client.get("/_test/admin-only", headers=auth_headers(traveler))
    ).status_code == 403
    assert (await client.get("/_test/admin-only", headers=auth_headers(admin))).status_code == 200
