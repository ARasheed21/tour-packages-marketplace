"""Phase B3: no-shows, automatic completion and the traveler's problem report (B§5, B§7)."""

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.outbox import OutboxEvent
from app.modules.audit.models import AuditEvent
from app.modules.bookings.closing import complete_due
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import User, UserRole
from tests.conftest import Drain
from tests.factories import (
    make_booking,
    make_provider,
    make_review,
    make_tour,
    make_tour_date,
    make_user,
)
from tests.helpers import auth_headers

S = BookingStatus
MINE = "/api/v1/bookings"
PROVIDER = "/api/v1/provider/bookings"
ADMIN = "/api/v1/admin/bookings"
Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(db_session, email="mona@example.com")


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


@pytest.fixture
async def tour(db_session: AsyncSession, provider: User) -> Tour:
    return await make_tour(db_session, provider, status=TourStatus.published)


@pytest.fixture
def worker_sessions(app: FastAPI) -> Sessions:
    maker: Sessions = app.state.worker.sessions
    return maker


async def _booking(
    session: AsyncSession, traveler: User, tour: Tour, days: int, status: S = S.accepted
) -> Booking:
    """A booking whose one-day tour starts `days` from today (00:00 UTC) and ends a day later."""
    date = await make_tour_date(session, tour, days_from_now=days)
    return await make_booking(session, traveler, tour, date, status=status, travelers=2)


async def _fresh(session: AsyncSession, booking: Booking) -> Booking:
    found = await session.get(Booking, booking.id, populate_existing=True)
    assert found is not None
    return found


async def _audit(session: AsyncSession, booking: Booking) -> list[tuple[str, Any, Any]]:
    stmt = select(AuditEvent).where(AuditEvent.entity_id == booking.id).order_by(AuditEvent.id)
    return [(e.action, e.changes, e.reason) for e in (await session.execute(stmt)).scalars()]


async def _events(session: AsyncSession) -> list[str]:
    return list(
        (await session.execute(select(OutboxEvent.type).order_by(OutboxEvent.id))).scalars()
    )


async def _reserved(session: AsyncSession, booking: Booking) -> int:
    date = await session.get(TourDate, booking.tour_date_id, populate_existing=True)
    assert date is not None
    return date.reserved_capacity


async def test_provider_marks_a_no_show_once_the_tour_has_started(
    client: AsyncClient, db_session: AsyncSession, provider: User, traveler: User, tour: Tour
) -> None:
    h = auth_headers(provider)
    ahead = await _booking(db_session, traveler, tour, days=2)
    r = await client.post(f"{PROVIDER}/{ahead.id}/no-show", headers=h)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_NOT_STARTED")

    started = await _booking(db_session, traveler, tour, days=0)
    r = await client.post(f"{PROVIDER}/{started.id}/no-show", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["status"], body["completed_by"], body["auto_complete_at"]) == (
        "no_show",
        "provider",
        None,
    )
    assert body["completed_at"] is not None
    # The places stay counted: the trip happened, whoever came.
    assert await _reserved(db_session, started) == 2
    assert (await _audit(db_session, started))[-1] == (
        "booking.no_show",
        {"status": ["accepted", "no_show"]},
        None,
    )
    assert (await _events(db_session))[-1] == "BookingNoShow"
    r = await client.post(f"{PROVIDER}/{started.id}/complete", headers=h)
    assert r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"


async def test_an_accepted_booking_says_when_it_completes_by_itself(
    client: AsyncClient, db_session: AsyncSession, provider: User, traveler: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour, days=2)
    await db_session.refresh(booking, ["tour_date"])
    r = await client.get(f"{MINE}/{booking.id}", headers=auth_headers(traveler))
    expected = booking.tour_date.ends_at + timedelta(days=3)
    assert r.json()["auto_complete_at"] == expected.isoformat().replace("+00:00", "Z")
    assert r.json()["completion_held"] is False


async def test_the_job_completes_what_is_due_and_skips_held_bookings(
    db_session: AsyncSession,
    worker_sessions: Sessions,
    client: AsyncClient,
    outbox: Any,
    drain: Drain,
    traveler: User,
    tour: Tour,
) -> None:
    due = await _booking(db_session, traveler, tour, days=-5)  # ended 4 days ago
    recent = await _booking(db_session, traveler, tour, days=-2)  # ended a day ago
    held = await _booking(db_session, traveler, tour, days=-6)
    held.completion_held_at = utc_now()
    held.completion_hold_note = "The guide never came."
    await db_session.flush()

    assert await complete_due(worker_sessions) == [due.id]
    assert await complete_due(worker_sessions) == []
    fresh = await _fresh(db_session, due)
    assert (fresh.status, fresh.completed_by) == (S.completed, "system")
    assert (await _fresh(db_session, recent)).status is S.accepted
    assert (await _fresh(db_session, held)).status is S.accepted
    assert (await _audit(db_session, due))[-1] == (
        "booking.completed",
        {"status": ["accepted", "completed"]},
        "auto_complete",
    )
    await drain()
    [(to, subject, text)] = outbox
    assert to == "mona@example.com" and "how was your tour" in subject.lower()
    [item] = (await client.get("/api/v1/notifications", headers=auth_headers(traveler))).json()[
        "items"
    ]
    assert item["body"].startswith("Your trip is marked as completed.")


async def test_two_jobs_at_once_complete_each_booking_once(sessions: Sessions) -> None:
    async with sessions() as s:
        traveler, provider = await make_user(s), await make_provider(s)
        tour = await make_tour(s, provider, status=TourStatus.published)
        bookings = [await _booking(s, traveler, tour, days=-6 - i) for i in range(4)]
        await s.commit()
    first, second = await asyncio.gather(complete_due(sessions), complete_due(sessions))
    assert sorted(first + second) == sorted(b.id for b in bookings)
    async with sessions() as s:
        actions = (
            await s.execute(
                select(AuditEvent.action).where(AuditEvent.action == "booking.completed")
            )
        ).scalars()
        assert len(list(actions)) == 4


async def test_a_traveler_reports_a_problem_and_holds_the_booking(
    client: AsyncClient,
    db_session: AsyncSession,
    provider: User,
    traveler: User,
    admin: User,
    tour: Tour,
    drain: Drain,
) -> None:
    h = auth_headers(traveler)
    ahead = await _booking(db_session, traveler, tour, days=2)
    r = await client.post(f"{MINE}/{ahead.id}/report-problem", headers=h, json={"note": "x"})
    assert r.json()["error"]["code"] == "TOUR_NOT_STARTED"

    booking = await _booking(db_session, traveler, tour, days=-1)
    note = {"note": "Nobody was at the meeting point. Call me on +20 100."}
    r = await client.post(f"{MINE}/{booking.id}/report-problem", headers=h, json=note)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["completion_held"], body["auto_complete_at"]) == (True, None)
    assert body["completion_hold_note"] == note["note"]
    # Reporting again changes nothing.
    again = await client.post(f"{MINE}/{booking.id}/report-problem", headers=h, json={"note": "y"})
    assert again.json()["completion_hold_note"] == note["note"]
    # The traveler's words reach neither the audit log nor the provider.
    assert await _audit(db_session, booking) == [
        ("booking.completion_held", {"held": [False, True]}, "problem_reported")
    ]
    seen = await client.get(f"{PROVIDER}/{booking.id}", headers=auth_headers(provider))
    assert seen.json()["completion_held"] is True and "meeting point" not in seen.text
    r = await client.post(f"{PROVIDER}/{booking.id}/complete", headers=auth_headers(provider))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "COMPLETION_HELD")

    await drain()
    to_provider = await client.get("/api/v1/notifications", headers=auth_headers(provider))
    assert [i["type"] for i in to_provider.json()["items"]] == ["booking_problem_reported"]
    to_admin = await client.get("/api/v1/notifications", headers=auth_headers(admin))
    [item] = to_admin.json()["items"]
    assert item["type"] == "booking_problem_reported_admin"
    assert "meeting point" not in str(item)

    listed = await client.get(ADMIN, headers=auth_headers(admin), params={"held": "true"})
    assert [b["id"] for b in listed.json()["items"]] == [str(booking.id)]
    assert listed.json()["items"][0]["completion_hold_note"] == note["note"]


async def test_reports_are_only_open_for_a_while(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour
) -> None:
    h, note = auth_headers(traveler), {"note": "Something went wrong."}
    # Past its auto-complete moment, though the job hasn't run yet.
    late = await _booking(db_session, traveler, tour, days=-5)
    r = await client.post(f"{MINE}/{late.id}/report-problem", headers=h, json=note)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "PROBLEM_WINDOW_CLOSED")
    # What our team completed, it has looked at.
    done = await _booking(db_session, traveler, tour, days=-1, status=S.completed)
    done.completed_by = "admin"
    await db_session.flush()
    r = await client.post(f"{MINE}/{done.id}/report-problem", headers=h, json=note)
    assert r.json()["error"]["code"] == "PROBLEM_WINDOW_CLOSED"
    pending = await _booking(db_session, traveler, tour, days=3, status=S.pending)
    r = await client.post(f"{MINE}/{pending.id}/report-problem", headers=h, json=note)
    assert r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"

    # Any other closed booking for 14 days after it was closed.
    for day, status in ((-20, S.no_show), (-30, S.completed)):
        closed = await _booking(db_session, traveler, tour, days=day, status=status)
        closed.completed_at, closed.completed_by = utc_now() - timedelta(days=13), "provider"
        old = await _booking(db_session, traveler, tour, days=day - 1, status=status)
        old.completed_at, old.completed_by = utc_now() - timedelta(days=15), "provider"
        await db_session.flush()
        r = await client.post(f"{MINE}/{closed.id}/report-problem", headers=h, json=note)
        assert (r.status_code, r.json()["completion_held"]) == (200, True), r.text
        r = await client.post(f"{MINE}/{old.id}/report-problem", headers=h, json=note)
        assert r.json()["error"]["code"] == "PROBLEM_WINDOW_CLOSED"


async def test_a_report_after_the_job_completed_the_booking_still_counts(
    client: AsyncClient,
    db_session: AsyncSession,
    worker_sessions: Sessions,
    traveler: User,
    tour: Tour,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    booking = await _booking(db_session, traveler, tour, days=-5)
    assert await complete_due(worker_sessions) == [booking.id]
    r = await client.post(
        f"{MINE}/{booking.id}/report-problem", headers=auth_headers(traveler), json={"note": "x"}
    )
    assert (r.json()["status"], r.json()["completion_held"]) == ("completed", True)


async def test_admin_decisions_end_the_report(
    client: AsyncClient, db_session: AsyncSession, admin: User, traveler: User, tour: Tour
) -> None:
    h = auth_headers(admin)
    booking = await _booking(db_session, traveler, tour, days=-1)
    booking.completion_held_at = utc_now()
    booking.completion_hold_note = "The bus broke down."
    await db_session.flush()

    r = await client.patch(f"{ADMIN}/{booking.id}", headers=h, json={"hold": False})
    assert r.status_code == 200, r.text
    assert (r.json()["completion_held"], r.json()["completion_hold_note"]) == (False, None)
    again = await client.patch(f"{ADMIN}/{booking.id}", headers=h, json={"hold": False})
    assert again.json()["error"]["code"] == "INVALID_STATE_TRANSITION"

    booking.completion_held_at = utc_now()
    await db_session.flush()
    r = await client.patch(f"{ADMIN}/{booking.id}", headers=h, json={"status": "no_show"})
    assert (r.json()["status"], r.json()["completed_by"], r.json()["completion_held"]) == (
        "no_show",
        "admin",
        False,
    )
    closed_at = r.json()["completed_at"]
    # Corrections both ways keep the moment it was first closed.
    r = await client.patch(f"{ADMIN}/{booking.id}", headers=h, json={"status": "completed"})
    assert (r.json()["status"], r.json()["completed_at"]) == ("completed", closed_at)
    await make_review(db_session, await _fresh(db_session, booking))
    r = await client.patch(f"{ADMIN}/{booking.id}", headers=h, json={"status": "no_show"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "REVIEW_EXISTS_FOR_BOOKING")
    assert [a for a, _, _ in await _audit(db_session, booking)] == [
        "booking.hold_released",
        "booking.no_show",
        "booking.corrected",
    ]


async def test_a_no_show_email_tells_the_traveler_how_to_object(
    client: AsyncClient,
    db_session: AsyncSession,
    provider: User,
    traveler: User,
    tour: Tour,
    outbox: Any,
    drain: Drain,
) -> None:
    booking = await _booking(db_session, traveler, tour, days=0)
    r = await client.post(f"{PROVIDER}/{booking.id}/no-show", headers=auth_headers(provider))
    assert r.status_code == 200
    await drain()
    [(to, subject, text)] = outbox
    assert to == "mona@example.com" and "no-show" in subject
    assert "report a problem" in text and f"/account/bookings/{booking.id}" in text
