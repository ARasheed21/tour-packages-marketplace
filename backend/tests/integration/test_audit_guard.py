"""Nothing changes or deletes audit events, except a transaction that says it is maintenance."""

from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.audit.models import AuditEvent
from tests.conftest import allow_audit_changes

Sessions = async_sessionmaker[AsyncSession]
BACKEND = Path(__file__).resolve().parents[2]
CHANGES = [
    "UPDATE audit_events SET action = 'tour.hidden'",
    "DELETE FROM audit_events",
    "TRUNCATE audit_events",
]


@pytest.fixture
async def event(sessions: Sessions) -> None:
    async with sessions() as s, s.begin():
        s.add(AuditEvent(action="tour.approved", entity_type="tour", actor_type="system"))


@pytest.mark.parametrize("change", CHANGES)
async def test_a_change_is_refused(sessions: Sessions, event: None, change: str) -> None:
    async with sessions() as s:
        with pytest.raises(DBAPIError, match="audit_events is append-only") as caught:
            await s.execute(text(change))
        assert getattr(caught.value.orig, "sqlstate", None) == "42501"  # insufficient_privilege
        await s.rollback()
        assert await s.scalar(select(AuditEvent.action)) == "tour.approved"


@pytest.mark.parametrize("change", CHANGES)
async def test_maintenance_lasts_one_transaction(
    sessions: Sessions, event: None, change: str
) -> None:
    async with sessions() as s:  # one connection throughout
        await allow_audit_changes(s)
        await s.execute(text(change))
        left = select(func.count()).where(AuditEvent.action == "tour.approved")
        assert await s.scalar(left) == 0
        s.add(AuditEvent(action="tour.approved", entity_type="tour", actor_type="system"))
        await s.commit()
        with pytest.raises(DBAPIError, match="append-only"):
            await s.execute(text(change))


def test_only_maintenance_code_switches_the_guard_off() -> None:
    allowed = {
        "app/modules/audit/retention.py",
        "app/modules/audit/seal.py",
        "tests/conftest.py",
        "tests/integration/test_audit_guard.py",  # this file, for the search itself
    }
    found = {
        path.relative_to(BACKEND).as_posix()
        for folder in ("app", "scripts", "tests")
        for path in (BACKEND / folder).rglob("*.py")
        if "audit.maintenance" in path.read_text(encoding="utf-8")
    }
    assert "tests/conftest.py" in found
    assert not found - allowed
