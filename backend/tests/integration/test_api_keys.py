"""API keys (GW§7.5): admins make them; the tick and /metrics take them."""

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import AuthSession, RefreshToken
from app.modules.gateway_admin.models import ApiKey
from app.modules.users.models import User, UserRole
from tests.factories import make_user
from tests.helpers import auth_headers

KEYS = "/api/v1/admin/api-keys"


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


async def new_key(client: AsyncClient, admin: User, *scopes: str, **body: Any) -> dict[str, Any]:
    r = await client.post(
        KEYS,
        headers=auth_headers(admin),
        json={"name": "GitHub jobs", "scopes": list(scopes)} | body,
    )
    assert r.status_code == 201, r.text
    created: dict[str, Any] = r.json()
    return created


async def test_a_key_is_shown_once_and_only_its_hash_is_kept(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    created = await new_key(client, admin, "jobs:run", "metrics:read", expires_in_days=30)
    raw = created["key"]
    assert raw.startswith(f"tpm_test_{created['prefix']}_")
    assert created["scopes"] == ["jobs:run", "metrics:read"]
    row = await db_session.get(ApiKey, created["id"])
    assert row is not None and raw not in (row.key_hash, row.prefix)
    assert row.expires_at is not None
    listed = (await client.get(KEYS, headers=auth_headers(admin))).json()["items"]
    assert [k["id"] for k in listed] == [created["id"]]
    assert "key" not in listed[0]
    assert (await db_session.scalars(select(AuditEvent.action))).all() == ["api_key.created"]


async def test_unknown_scopes_are_refused(client: AsyncClient, admin: User) -> None:
    r = await client.post(
        KEYS, headers=auth_headers(admin), json={"name": "x", "scopes": ["admin:everything"]}
    )
    assert r.status_code == 422


async def test_the_tick_takes_a_jobs_key(
    client: AsyncClient, app: FastAPI, admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.modules.jobs.router.reconcile_due", lambda _: False)
    jobs = (await new_key(client, admin, "jobs:run"))["key"]
    metrics = (await new_key(client, admin, "metrics:read"))["key"]
    r = await client.post("/internal/tick", headers={"Authorization": f"ApiKey {jobs}"})
    assert r.status_code == 200, r.text
    r = await client.post("/internal/tick", headers={"X-API-Key": metrics})
    assert r.status_code == 404  # without the scope, the tick does not exist
    monkeypatch.setattr(app.state.settings, "jobs_token", SecretStr("t" * 40))
    r = await client.post("/internal/tick", headers={"Authorization": f"Bearer {'t' * 40}"})
    assert r.status_code == 200  # JOBS_TOKEN keeps working until G3 switches jobs.yml


async def test_metrics_take_a_metrics_key_when_hosted(
    client: AsyncClient, app: FastAPI, admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    metrics = (await new_key(client, admin, "metrics:read"))["key"]
    jobs = (await new_key(client, admin, "jobs:run"))["key"]
    monkeypatch.setattr(app.state.settings, "environment", "production")
    assert (await client.get("/metrics")).status_code == 404
    assert (await client.get("/metrics", headers={"X-API-Key": metrics})).status_code == 200
    r = await client.get("/metrics", headers={"X-API-Key": jobs})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "INSUFFICIENT_SCOPE")
    r = await client.get("/metrics", headers={"X-API-Key": metrics[:-3] + "zzz"})
    assert r.status_code == 401


async def test_revoked_and_expired_keys_stop_at_once(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    created = await new_key(client, admin, "jobs:run")
    headers = {"X-API-Key": created["key"]}
    assert (await client.post("/internal/tick", headers=headers)).status_code == 200
    key = await db_session.get(ApiKey, created["id"])
    assert key is not None and key.last_used_at is not None
    r = await client.delete(f"{KEYS}/{created['id']}", headers=auth_headers(admin))
    assert r.status_code == 204
    assert (await client.post("/internal/tick", headers=headers)).status_code == 404
    r = await client.delete(f"{KEYS}/{created['id']}", headers=auth_headers(admin))
    assert r.status_code == 404

    other = await new_key(client, admin, "jobs:run")
    await db_session.execute(
        update(ApiKey).where(ApiKey.id == other["id"]).values(expires_at=utc_now())
    )
    r = await client.post("/internal/tick", headers={"X-API-Key": other["key"]})
    assert r.status_code == 404


async def test_session_details_are_forgotten_after_90_days(
    client: AsyncClient, db_session: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.modules.jobs.router.reconcile_due", lambda _: False)
    user = await make_user(db_session)
    old = utc_now() - timedelta(days=91)
    for created in (old, utc_now()):
        session_id = uuid4()
        db_session.add(
            AuthSession(
                id=session_id,
                user_id=user.id,
                auth_method="password",
                created_at=created,
                last_used_at=created,
                expires_at=created + timedelta(days=90),
                user_agent_summary="Chrome on Windows",
                ip_prefix="10.0.0.0/24",
            )
        )
        # Still usable, or the session would be deleted instead.
        token = RefreshToken(
            user_id=user.id,
            token_hash=uuid4().hex,
            family_id=session_id,
            expires_at=utc_now() + timedelta(days=1),
        )
        db_session.add(token)
    await db_session.flush()
    key = (await new_key(client, admin, "jobs:run"))["key"]
    r = await client.post("/internal/tick", headers={"X-API-Key": key})
    assert r.json()["jobs"]["session_details_wiped"] == 1
    rows = (await db_session.scalars(select(AuthSession).order_by(AuthSession.created_at))).all()
    await db_session.refresh(rows[0])
    assert (rows[0].ip_prefix, rows[0].user_agent_summary) == (None, None)
    assert rows[1].ip_prefix == "10.0.0.0/24"
