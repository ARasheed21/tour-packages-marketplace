"""The hash chain: sealing, checking, and retention moving its start (A§10)."""

import asyncio
from datetime import timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.rate_limit import RateLimiter
from app.modules.audit.models import AuditChain, AuditEvent
from app.modules.audit.retention import purge
from app.modules.audit.seal import seal, verify
from app.modules.users.models import UserRole
from tests.conftest import allow_audit_changes
from tests.factories import make_user
from tests.helpers import auth_headers

Sessions = async_sessionmaker[AsyncSession]
NOW = utc_now()
URL = "/api/v1/admin/audit-events/verify"


@pytest.fixture
def worker_sessions(app: FastAPI) -> Sessions:
    maker: Sessions = app.state.worker.sessions
    return maker


def _event(minutes: float, action: str = "tour.approved") -> AuditEvent:
    return AuditEvent(
        action=action,
        entity_type="tour",
        actor_type="user",
        changes={"status": ["pending_review", "published"]},
        ip_address="203.0.113.7",
        created_at=NOW - timedelta(minutes=minutes),
    )


async def _add(session: AsyncSession, *events: AuditEvent) -> list[int]:
    session.add_all(events)
    await session.flush()
    return [e.seq for e in events]


async def _skip_a_number(session: AsyncSession) -> None:
    """What an insert that rolled back leaves: a number nobody will get."""
    await session.execute(text("SELECT nextval(pg_get_serial_sequence('audit_events', 'seq'))"))


async def _chain(session: AsyncSession) -> AuditChain:
    stmt = select(AuditChain).execution_options(populate_existing=True)
    return (await session.scalars(stmt)).one()


async def _hashes(session: AsyncSession, seqs: list[int]) -> list[bytes | None]:
    stmt = (
        select(AuditEvent.hash)
        .where(AuditEvent.seq.in_(seqs))
        .order_by(AuditEvent.seq)
        .execution_options(populate_existing=True)
    )
    return list((await session.scalars(stmt)).all())


async def test_sealing_goes_on_from_the_head(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    first = await _add(db_session, *(_event(300 - i) for i in range(3)))
    result = await seal(worker_sessions, NOW)
    assert result["audit_sealed"] == 3
    chain = await _chain(db_session)
    assert chain.head_seq == first[-1]
    assert result["audit_head"] == {"seq": first[-1], "hash": chain.head_hash.hex()}  # type: ignore[union-attr]
    old_hashes = await _hashes(db_session, first)
    assert all(old_hashes) and old_hashes[-1] == chain.head_hash

    more = await _add(db_session, _event(200), _event(100))
    assert (await seal(worker_sessions, NOW))["audit_sealed"] == 2
    assert (await _chain(db_session)).head_seq == more[-1]
    assert await _hashes(db_session, first) == old_hashes  # nothing sealed twice
    assert (await verify(db_session)).ok
    assert (await seal(worker_sessions, NOW))["audit_sealed"] == 0


async def test_the_newest_minutes_wait(db_session: AsyncSession, worker_sessions: Sessions) -> None:
    old, new = await _add(db_session, _event(120), _event(4))
    assert (await seal(worker_sessions, NOW))["audit_sealed"] == 1
    assert (await _chain(db_session)).head_seq == old
    assert await _hashes(db_session, [new]) == [None]


async def test_an_old_gap_is_skipped_a_recent_one_waits(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    [a] = await _add(db_session, _event(180))
    await _skip_a_number(db_session)  # neighbours older than an hour: rolled back long ago
    [b] = await _add(db_session, _event(120))
    [c] = await _add(db_session, _event(30))
    await _skip_a_number(db_session)  # recent: may still be a transaction in flight
    [d] = await _add(db_session, _event(20))
    assert (await seal(worker_sessions, NOW))["audit_sealed"] == 3
    assert (await _chain(db_session)).head_seq == c
    hashes = await _hashes(db_session, [a, b, c, d])
    assert all(hashes[:3]) and hashes[3] is None
    # An hour later the gap is old, and sealing goes past it.
    assert (await seal(worker_sessions, NOW + timedelta(hours=1)))["audit_sealed"] == 1
    assert (await _chain(db_session)).head_seq == d
    assert (await verify(db_session)).ok


async def test_two_seals_at_once_make_one_chain(sessions: Sessions) -> None:
    async with sessions() as s, s.begin():
        s.add_all(_event(300 - i) for i in range(20))
    results = await asyncio.gather(seal(sessions, NOW), seal(sessions, NOW))
    assert sorted(r["audit_sealed"] for r in results) == [0, 20]
    async with sessions() as s:
        result = await verify(s)
        assert (result.ok, result.checked) == (True, 20)


async def test_session_actions_stay_out_of_the_chain(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    seqs = await _add(
        db_session, _event(90), _event(80, "user.logged_in"), _event(70, "user.password_reset")
    )
    assert (await seal(worker_sessions, NOW))["audit_sealed"] == 1
    hashes = await _hashes(db_session, seqs)
    assert hashes[0] and hashes[1:] == [None, None]
    assert (await _chain(db_session)).head_seq == seqs[-1]
    result = await verify(db_session)
    assert (result.ok, result.checked, result.head_seq) == (True, 1, seqs[-1])


async def _sealed(db: AsyncSession, sessions: Sessions, n: int) -> list[int]:
    seqs = await _add(db, *(_event(300 - i) for i in range(n)))
    await seal(sessions, NOW)
    await allow_audit_changes(db)
    return seqs


async def test_a_changed_entry_is_found(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    seqs = await _sealed(db_session, worker_sessions, 4)
    await db_session.execute(
        text('UPDATE audit_events SET changes = \'{"status": ["x", "y"]}\' WHERE seq = :s'),
        {"s": seqs[1]},
    )
    result = await verify(db_session)
    assert (result.ok, result.first_bad_seq, result.next_from_seq) == (False, seqs[1], None)


async def test_a_removed_entry_is_found(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    seqs = await _sealed(db_session, worker_sessions, 4)
    await db_session.execute(text("DELETE FROM audit_events WHERE seq = :s"), {"s": seqs[1]})
    result = await verify(db_session)
    assert (result.ok, result.first_bad_seq) == (False, seqs[2])


async def test_removing_the_newest_entries_is_found(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    seqs = await _sealed(db_session, worker_sessions, 3)
    await db_session.execute(text("DELETE FROM audit_events WHERE seq = :s"), {"s": seqs[-1]})
    result = await verify(db_session)
    assert (result.ok, result.first_bad_seq) == (False, seqs[-1])


async def test_a_resealed_entry_is_found_by_the_entry_after_it(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    """Rewriting one entry and its own hash doesn't help: the next hash depends on it."""
    seqs = await _sealed(db_session, worker_sessions, 3)
    await db_session.execute(
        text("UPDATE audit_events SET note = 'x', hash = '\\x00'::bytea WHERE seq = :s"),
        {"s": seqs[0]},
    )
    assert (await verify(db_session)).first_bad_seq == seqs[0]


async def test_a_check_goes_on_where_the_last_call_stopped(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    seqs = await _sealed(db_session, worker_sessions, 5)
    first = await verify(db_session, limit=2)
    assert (first.ok, first.checked, first.next_from_seq) == (True, 2, seqs[1])
    second = await verify(db_session, first.next_from_seq, limit=2)
    assert (second.checked, second.next_from_seq) == (2, seqs[3])
    last = await verify(db_session, second.next_from_seq, limit=2)
    assert (last.ok, last.checked, last.next_from_seq) == (True, 1, None)


async def test_a_check_stops_in_time(db_session: AsyncSession, worker_sessions: Sessions) -> None:
    await _sealed(db_session, worker_sessions, 2)
    ticks = iter([0.0, 11.0])
    result = await verify(db_session, clock=lambda: next(ticks))
    assert (result.ok, result.checked, result.next_from_seq) == (True, 0, 0)


async def test_retention_moves_the_anchor_and_the_check_still_passes(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    day = 1440
    old = await _add(db_session, _event(800 * day), _event(799 * day))
    [session_row] = await _add(db_session, _event(798 * day, "user.logged_in"))
    kept = await _add(db_session, _event(10 * day), _event(day))
    await seal(worker_sessions, NOW)
    # Too new to be sealed: retention waits for the seal, even when it's old enough.
    [unsealed] = await _add(db_session, _event(1))
    assert (await verify(db_session)).checked == 4
    old_hashes = await _hashes(db_session, old)

    counts = await purge(worker_sessions, NOW)
    assert (counts["audit_sessions_deleted"], counts["audit_deleted"]) == (1, 2)
    chain = await _chain(db_session)
    assert chain.anchor_seq == old[-1]
    assert chain.anchor_hash == old_hashes[-1]
    left = await db_session.scalars(
        select(AuditEvent.seq).order_by(AuditEvent.seq).execution_options(populate_existing=True)
    )
    assert list(left) == [*kept, unsealed]
    assert session_row < kept[0]
    result = await verify(db_session)
    assert (result.ok, result.checked) == (True, 2)


async def test_retention_deletes_nothing_unsealed(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    await _add(db_session, _event(800 * 1440))
    assert (await purge(worker_sessions, NOW))["audit_deleted"] == 0
    await seal(worker_sessions, NOW)
    assert (await purge(worker_sessions, NOW))["audit_deleted"] == 1
    assert (await verify(db_session)).ok


# The endpoint


async def test_admins_check_the_log(
    client: AsyncClient, db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    h = auth_headers(admin)
    assert (await client.get(URL, headers=h)).json() == {
        "ok": True,
        "checked": 0,
        "first_bad_seq": None,
        "next_from_seq": None,
        "head_seq": 0,
    }
    seqs = await _add(db_session, _event(90), _event(80))
    await seal(worker_sessions, NOW)
    r = await client.get(URL, headers=h, params={"from_seq": 0})
    assert r.json() | {"head_seq": None} == {
        "ok": True,
        "checked": 2,
        "first_bad_seq": None,
        "next_from_seq": None,
        "head_seq": None,
    }
    await allow_audit_changes(db_session)
    await db_session.execute(
        text("UPDATE audit_events SET note = 'x' WHERE seq = :s"), {"s": seqs[1]}
    )
    body = (await client.get(URL, headers=h)).json()
    assert (body["ok"], body["first_bad_seq"]) == (False, seqs[1])


@pytest.mark.parametrize("from_seq", ["-1", "x", str(2**63)])
async def test_a_bad_start_is_refused(
    client: AsyncClient, db_session: AsyncSession, from_seq: str
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    r = await client.get(URL, headers=auth_headers(admin), params={"from_seq": from_seq})
    assert r.status_code == 422


async def test_checks_are_rate_limited(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.rate_limiter = RateLimiter(enabled=True)
    h = auth_headers(await make_user(db_session, role=UserRole.admin))
    for _ in range(30):
        assert (await client.get(URL, headers=h)).status_code == 200
    r = await client.get(URL, headers=h)
    assert (r.status_code, r.json()["error"]["code"]) == (429, "RATE_LIMITED")


async def test_the_tick_seals_and_publishes_the_head(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app.state.settings, "jobs_token", SecretStr("t" * 40))
    [seq] = await _add(db_session, _event(60))
    r = await client.post("/internal/tick", headers={"Authorization": "Bearer " + "t" * 40})
    body = r.json()
    audit_jobs = [k for k in body["jobs"] if k.startswith("audit_")]
    assert audit_jobs[-1] == "audit_sealed" and body["jobs"]["audit_sealed"] == 1
    [sealed] = await _hashes(db_session, [seq])
    assert body["audit_head"] == {"seq": seq, "hash": sealed.hex()}  # type: ignore[union-attr]
