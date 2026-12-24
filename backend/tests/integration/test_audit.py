"""The writer of the audit log: it adds the context, and stays in the caller's transaction."""

from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from structlog.testing import capture_logs
from uuid6 import uuid7

from app.contracts.audit import REDACTED, AuditEntry
from app.core.audit_context import AuditContext, audit_context_ctx
from app.core.config import get_settings
from app.core.db import get_session
from app.gateway import request_id_ctx
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.audit.service import MAX_ENTRY_SIZE, record
from app.modules.users.models import UserRole
from tests.factories import make_user
from tests.helpers import auth_headers


def _entry(**values: Any) -> AuditEntry:
    fields = {
        "action": "tour.approved",
        "entity_type": "tour",
        "entity_id": uuid7(),
        "actor_id": uuid7(),
    }
    return AuditEntry(**(fields | values))


async def test_every_field_is_stored(db_session: AsyncSession) -> None:
    entry = _entry(
        action="tour.rejected",
        changes={"status": ["pending_review", "rejected"]},
        reason="blurry",
        note="Blurry photos",
        metadata={"count": 2},
    )
    token = request_id_ctx.set("req_test123")
    try:
        await record(db_session, entry)
    finally:
        request_id_ctx.reset(token)
    row = (await db_session.execute(select(AuditEvent))).scalar_one()
    assert (row.actor_id, row.actor_type) == (entry.actor_id, "user")
    assert (row.action, row.entity_type) == ("tour.rejected", "tour")
    assert (row.entity_id, row.changes) == (entry.entity_id, entry.changes)
    assert (row.reason, row.note, row.metadata_) == ("blurry", "Blurry photos", {"count": 2})
    assert (row.request_id, row.source) == ("req_test123", "tour-marketplace")


async def test_a_request_adds_its_context(client: AsyncClient, db_session: AsyncSession) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    h = auth_headers(admin) | {"User-Agent": "Firefox " + "x" * 300, "X-Request-ID": "req-1"}
    r = await client.post("/api/v1/admin/categories", headers=h, json={"name": "Diving"})
    assert r.status_code == 201, r.text
    row = (await db_session.execute(select(AuditEvent))).scalar_one()
    assert (str(row.ip_address), row.request_id) == ("127.0.0.1", "req-1")
    assert row.user_agent == "Firefox " + "x" * 192
    assert audit_context_ctx.get() == AuditContext()  # nothing stays behind


async def test_the_address_is_the_visitors_not_the_proxys(db_session: AsyncSession) -> None:
    from httpx import ASGITransport

    app: FastAPI = create_app(get_settings().model_copy(update={"client_ip_header": "x-real-ip"}))
    app.dependency_overrides[get_session] = lambda: db_session
    h = auth_headers(await make_user(db_session, role=UserRole.admin)) | {"X-Real-IP": "9.8.7.6"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/v1/admin/categories", headers=h, json={"name": "Diving"})
    assert r.status_code == 201, r.text
    row = (await db_session.execute(select(AuditEvent))).scalar_one()
    assert str(row.ip_address) == "9.8.7.6"


async def test_outside_a_request_there_is_no_context(db_session: AsyncSession) -> None:
    row = await record(db_session, _entry(actor_id=None))
    await db_session.refresh(row)
    assert (row.actor_type, row.ip_address, row.user_agent) == ("system", None, None)


async def test_the_system_does_not_get_the_callers_address(db_session: AsyncSession) -> None:
    token = audit_context_ctx.set(AuditContext("1.2.3.4", "curl"))  # such as the tick's
    try:
        system = await record(db_session, _entry(actor_id=None))
        person = await record(db_session, _entry())
    finally:
        audit_context_ctx.reset(token)
    assert (system.ip_address, system.user_agent) == (None, None)
    assert (person.ip_address, person.user_agent) == ("1.2.3.4", "curl")


async def test_a_rollback_leaves_no_entry(sessions: async_sessionmaker[AsyncSession]) -> None:
    async with sessions() as s:
        await record(s, _entry())
        await s.rollback()
    async with sessions() as s:
        assert await s.scalar(select(func.count()).select_from(AuditEvent)) == 0


def _too_large() -> AuditEntry:
    return _entry(
        action="category.updated",
        changes={"description": ["a", "ن" * MAX_ENTRY_SIZE], "name": ["x", "y"]},
        metadata={"ids": ["1"]},
    )


async def test_a_too_large_entry_is_an_error(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="category.updated is too large"):
        await record(db_session, _too_large())
    assert await db_session.scalar(select(func.count()).select_from(AuditEvent)) == 0


@pytest.mark.parametrize("environment", ["staging", "production"])
async def test_when_hosted_it_is_cut_down(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    hosted = get_settings().model_copy(update={"environment": environment})
    monkeypatch.setattr("app.modules.audit.service.get_settings", lambda: hosted)
    with capture_logs() as logs:
        row = await record(db_session, _too_large())
    hidden = [REDACTED, REDACTED]
    assert row.changes == {"description": hidden, "name": hidden}
    assert row.metadata_ == {"ids": REDACTED}
    [line] = logs
    assert (line["event"], line["action"]) == ("audit_entry_too_large", "category.updated")
    assert line["size"] > MAX_ENTRY_SIZE
    assert set(line) == {"event", "action", "size", "log_level"}  # none of the content


async def test_two_long_descriptions_fit(db_session: AsyncSession) -> None:
    """The longest change the API allows (2000 characters each) is no reason to cut anything."""
    changes = {"description": ["ن" * 2000, "م" * 2000]}
    assert (await record(db_session, _entry(changes=changes))).changes == changes
