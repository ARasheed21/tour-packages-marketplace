"""What the website's server relies on (GW§8): its configuration, what it may cache, the bot
check on the real forms, and the documentation page it passes on."""

import hashlib
import re
from base64 import b64encode
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.main import create_app
from app.modules.gateway_admin.models import GatewayBlock
from app.modules.tours.models import TourStatus
from app.modules.users.models import UserRole
from tests.factories import make_provider, make_tour, make_user
from tests.helpers import auth_headers
from tests.unit.gateway.helpers import client as plain_client

SECRET = "the-secret-of-the-edge-of-at-least-32-bytes"
CONFIG = "/internal/edge-config"
PUBLIC = "public, max-age=0, s-maxage=60"


async def test_only_the_edge_reads_its_configuration(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as s:
        s.add(GatewayBlock(network="198.51.100.0/24", reason="x"))
        s.add(GatewayBlock(network="2001:db8::/48", reason="x"))
        await s.commit()
    settings = get_settings().model_copy(update={"edge_secrets": SecretStr(SECRET)})
    app = create_app(settings)
    edge = {"X-Proxy-Secret": SECRET}
    async with plain_client(app) as c:
        assert (await c.get(CONFIG)).status_code == 404
        assert (await c.get(CONFIG, headers={"X-Proxy-Secret": "guess"})).status_code == 404
        r = await c.get(CONFIG, headers=edge)
        assert r.status_code == 200
        assert r.json()["blocks"] == ["198.51.100.0/24", "2001:db8::/48"]
        again = await c.get(CONFIG, headers=edge | {"If-None-Match": r.headers["ETag"]})
        assert (again.status_code, again.content) == (304, b"")
    await app.state.engine.dispose()


@pytest.mark.parametrize(("scope", "status"), [("edge:config", 200), ("jobs:run", 404)])
async def test_an_api_key_needs_the_scope(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, scope: str, status: int
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    made = await client.post(
        "/api/v1/admin/api-keys",
        headers=auth_headers(admin),
        json={"name": "edge", "scopes": [scope]},
    )
    r = await client.get(CONFIG, headers={"X-API-Key": made.json()["key"]})
    assert r.status_code == status


async def test_only_the_public_catalog_may_be_cached(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    user = await make_user(db_session, email="reader@example.com")
    for path in (
        "/categories",
        "/destinations",
        "/tours",
        f"/tours/{tour.id}",
        f"/tours/{tour.id}/reviews",
    ):
        r = await client.get(f"/api/v1{path}")
        assert (r.status_code, r.headers["Cache-Control"]) == (200, PUBLIC), path
    # Free places change with every booking; the rest is somebody's own, or an error.
    for path, headers in (
        (f"/tours/{tour.id}/dates", {}),
        ("/me", auth_headers(user)),
        (f"/tours/{UUID(int=0)}", {}),
        ("/tours?sort=nonsense", {}),
    ):
        r = await client.get(f"/api/v1{path}", headers=headers)
        assert r.headers["Cache-Control"] == "no-store", path


class _Human:
    async def verify(self, token: str, address: str | None) -> bool:
        return token == "person"


@pytest.fixture
def human(app: FastAPI) -> dict[str, str]:
    app.state.gateway.human = _Human()
    return {"X-Human-Check": "person"}


REGISTRATION = {
    "account_type": "traveler",
    "name": "Mona Hassan",
    "email": "new-person@example.com",
    "password": "Passw0rd!",
}


async def test_registration_and_recovery_need_a_person(
    client: AsyncClient, human: dict[str, str]
) -> None:
    for path, body, done in (
        ("/api/v1/auth/register", REGISTRATION, 201),
        ("/api/v1/auth/forgot-password", {"email": "new-person@example.com"}, 202),
    ):
        for headers in ({}, {"X-Human-Check": "bot"}):
            r = await client.post(path, json=body, headers=headers)
            assert (r.status_code, r.json()["error"]["code"]) == (403, "HUMAN_CHECK_FAILED")
        assert (await client.post(path, json=body, headers=human)).status_code == done


async def test_login_needs_a_person_after_three_wrong_passwords(
    client: AsyncClient, human: dict[str, str]
) -> None:
    await client.post("/api/v1/auth/register", json=REGISTRATION, headers=human)
    right = {"email": REGISTRATION["email"], "password": REGISTRATION["password"]}
    assert (await client.post("/api/v1/auth/login", json=right)).status_code == 200
    for _ in range(3):
        wrong = await client.post("/api/v1/auth/login", json=right | {"password": "not-this-1"})
        assert wrong.status_code == 401
    r = await client.post("/api/v1/auth/login", json=right)
    assert (r.status_code, r.json()["error"]["code"]) == (403, "HUMAN_CHECK_FAILED")
    assert (await client.post("/api/v1/auth/login", json=right, headers=human)).status_code == 200


async def test_the_documentation_runs_only_the_scripts_it_names(client: AsyncClient) -> None:
    r = await client.get("/docs")
    assert r.status_code == 200
    policy = r.headers["Content-Security-Policy"]
    [inline] = re.findall(r"<script>(.*?)</script>", r.text, re.DOTALL)
    assert f"'sha256-{b64encode(hashlib.sha256(inline.encode()).digest()).decode()}'" in policy
    assert "'unsafe-inline'" not in policy.split("script-src")[1].split(";")[0]
    [source] = re.findall(r'<script src="([^"]+)"\s+integrity="sha384-', r.text)
    assert source in policy
    assert (await client.get("/redoc")).status_code == 404
