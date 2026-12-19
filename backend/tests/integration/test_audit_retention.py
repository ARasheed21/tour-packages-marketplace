"""Addresses and old entries go away a little at a time (A§8.4)."""

from datetime import timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.modules.audit.models import AuditEvent
from app.modules.audit.retention import purge

Sessions = async_sessionmaker[AsyncSession]
NOW = utc_now()


@pytest.fixture
def worker_sessions(app: FastAPI) -> Sessions:
    maker: Sessions = app.state.worker.sessions
    return maker


def _event(days: float, action: str = "tour.approved", ip: str | None = "1.2.3.4") -> AuditEvent:
    return AuditEvent(
        action=action,
        entity_type="tour",
        actor_type="user",
        ip_address=ip,
        user_agent="Firefox" if ip else None,
        created_at=NOW - timedelta(days=days),
    )


async def _left(session: AsyncSession) -> list[tuple[str, int, bool, bool]]:
    """Action, age in days, and whether the address and the browser are still there."""
    rows = await session.scalars(
        select(AuditEvent).order_by(AuditEvent.created_at).execution_options(populate_existing=True)
    )
    return [
        (
            e.action,
            round((NOW - e.created_at).total_seconds() / 86400),
            *map(bool, (e.ip_address, e.user_agent)),
        )
        for e in rows
    ]


async def test_both_sides_of_each_limit(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    minute = 1 / 1440
    for action in ("user.logged_in", "user.password_reset", "tour.approved"):
        db_session.add_all([_event(90 + minute, action), _event(90 - minute, action)])
    db_session.add_all([_event(730 + minute, ip=None), _event(730 - minute, ip=None)])
    await db_session.flush()

    assert await purge(worker_sessions, NOW) == {
        "audit_ip_wiped": 3,
        "audit_sessions_deleted": 2,
        "audit_deleted": 1,
    }
    assert sorted(await _left(db_session)) == [
        ("tour.approved", 90, False, False),
        ("tour.approved", 90, True, True),
        ("tour.approved", 730, False, False),
        ("user.logged_in", 90, True, True),
        ("user.password_reset", 90, True, True),
    ]
    assert set((await purge(worker_sessions, NOW)).values()) == {0}


async def test_a_run_takes_a_limited_number_per_step(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    db_session.add_all(_event(100 + i) for i in range(3))
    db_session.add_all(_event(200 + i, "user.logged_in", ip=None) for i in range(3))
    db_session.add_all(_event(800 + i, ip=None) for i in range(3))
    await db_session.flush()
    counts = [list((await purge(worker_sessions, NOW, limit=2)).values()) for _ in range(3)]
    assert counts == [[2, 2, 2], [1, 1, 1], [0, 0, 0]]


async def test_the_guard_is_back_afterwards(sessions: Sessions) -> None:
    async with sessions() as s, s.begin():
        s.add_all([_event(800), _event(1)])
    assert (await purge(sessions, NOW))["audit_deleted"] == 1
    async with sessions() as s:
        assert len(await _left(s)) == 1
        with pytest.raises(DBAPIError, match="append-only"):
            await s.execute(text("DELETE FROM audit_events"))


async def test_the_tick_reports_the_counts(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state.settings, "jobs_token", SecretStr("t" * 40))
    db_session.add_all([_event(100), _event(100, "user.logged_in"), _event(800, ip=None)])
    await db_session.flush()
    r = await client.post("/internal/tick", headers={"Authorization": "Bearer " + "t" * 40})
    jobs = r.json()["jobs"]
    assert list(jobs)[-3:] == ["audit_ip_wiped", "audit_sessions_deleted", "audit_deleted"]
    assert [jobs[k] for k in list(jobs)[-3:]] == [2, 1, 1]
