"""Every /api/v1/admin route must reject non-admins (403) and anonymous callers (401)."""

import re

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import UserRole
from scripts.export_openapi import build_openapi
from tests.factories import make_provider, make_user
from tests.helpers import auth_headers

PLACEHOLDER = "01a26690-0000-7000-8000-000000000000"
ADMIN_ROUTES = sorted(
    (method.upper(), re.sub(r"\{[^}]+\}", PLACEHOLDER, path))
    for path, item in build_openapi()["paths"].items()
    if path.startswith("/api/v1/admin")
    for method in item
)


def test_admin_routes_were_discovered() -> None:
    assert len(ADMIN_ROUTES) >= 10


@pytest.mark.parametrize(("method", "path"), ADMIN_ROUTES)
async def test_admin_route_rejects_non_admins(
    client: AsyncClient, db_session: AsyncSession, method: str, path: str
) -> None:
    traveler = await make_user(db_session, role=UserRole.traveler)
    provider = await make_provider(db_session)
    for user in (traveler, provider):
        r = await client.request(method, path, headers=auth_headers(user), json={})
        assert r.status_code == 403, (user.role, r.text)
    anon = await client.request(method, path, json={})
    assert anon.status_code == 401
