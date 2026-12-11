"""Every /api/v1/provider route must reject other roles (403) and anonymous callers (401)."""

import re

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import ApprovalStatus, UserRole
from scripts.export_openapi import build_openapi
from tests.factories import make_provider, make_user
from tests.helpers import auth_headers

PLACEHOLDER = "01a26690-0000-7000-8000-000000000000"
PROVIDER_ROUTES = sorted(
    (method.upper(), re.sub(r"\{[^}]+\}", PLACEHOLDER, path))
    for path, item in build_openapi()["paths"].items()
    if path.startswith("/api/v1/provider")
    for method in item
)


def test_provider_routes_were_discovered() -> None:
    assert len(PROVIDER_ROUTES) >= 8


@pytest.mark.parametrize(("method", "path"), PROVIDER_ROUTES)
async def test_provider_route_rejects_other_roles(
    client: AsyncClient, db_session: AsyncSession, method: str, path: str
) -> None:
    for role in (UserRole.traveler, UserRole.admin):
        user = await make_user(db_session, role=role)
        r = await client.request(method, path, headers=auth_headers(user), json={})
        assert r.status_code == 403, (role, r.text)
    assert (await client.request(method, path, json={})).status_code == 401


@pytest.mark.parametrize(
    ("method", "path"), [r for r in PROVIDER_ROUTES if r[0] != "GET" and "/tour" in r[1]]
)
async def test_suspended_provider_cannot_change_tours(
    client: AsyncClient, db_session: AsyncSession, method: str, path: str
) -> None:
    user = await make_provider(db_session, approval_status=ApprovalStatus.suspended)
    r = await client.request(method, path, headers=auth_headers(user), json={})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "PROVIDER_SUSPENDED"
