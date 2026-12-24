"""Reminders from the tick, and telling people about completed tours and reviews (D§8.3, D§11)."""

import asyncio
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.outbox import OutboxEvent
from app.integrations import notifications as integration
from app.integrations.notifications import scan_reminders
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.tours.models import TourStatus
from app.modules.users.models import User, UserStatus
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
OWNER = "owner@nile.example.com"
MONA = "mona@example.com"
TOKEN = "t" * 40
Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session, email=OWNER)


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(db_session, email=MONA)


@pytest.fixture
def worker_sessions(app: FastAPI) -> Sessions:
    maker: Sessions = app.state.worker.sessions
    return maker


async def _booking(
    session: AsyncSession, traveler: User, provider: User, status: BookingStatus, days: int
) -> Booking:
    tour = await make_tour(session, provider, status=TourStatus.published, title="Nile Cruise")
    date = await make_tour_date(session, tour, days_from_now=days)
    # Completed when the tour started: review reminders count from then.
    closed = {"completed_at": date.starts_at} if status is S.completed else {}
    return await make_booking(session, traveler, tour, date, status=status, **closed)


async def _events(session: AsyncSession) -> list[tuple[str, str]]:
    """(type, dedupe key) of every event."""
    rows = await session.execute(
        select(OutboxEvent.type, OutboxEvent.dedupe_key).order_by(OutboxEvent.id)
    )
    return [(t, k) for t, k in rows]


async def _inbox(client: AsyncClient, user: User) -> list[dict[str, Any]]:
    r = await client.get("/api/v1/notifications", headers=auth_headers(user))
    items: list[dict[str, Any]] = r.json()["items"]
    return items


async def test_tomorrows_booking_is_reminded_once_over_two_ticks(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Any,
    provider: User,
    traveler: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state.settings, "jobs_token", SecretStr(TOKEN))
    booking = await _booking(db_session, traveler, provider, S.accepted, 1)
    auth = {"Authorization": f"Bearer {TOKEN}"}
    first = await client.post("/internal/tick", headers=auth)
    second = await client.post("/internal/tick", headers=auth)
    assert (first.json()["jobs"]["reminders"], second.json()["jobs"]["reminders"]) == (1, 0)
    assert await _events(db_session) == [
        ("TourDateApproaching", f"TourDateApproaching:{booking.id}")
    ]
    [(to, subject, text)] = outbox  # the provider gets no email
    assert (to, subject) == (MONA, "Your tour starts soon")
    assert "Starts: " in text and "(UTC time)" in text
    assert "Nile Cruise" in text and f"/account/bookings/{booking.id}" in text
    [mine] = await _inbox(client, traveler)
    assert (mine["type"], mine["category"]) == ("tour_date_approaching", "reminders")
    assert mine["link"] == f"/account/bookings/{booking.id}"
    [theirs] = await _inbox(client, provider)
    assert theirs["link"] == f"/provider/bookings/{booking.id}"
    assert theirs["title"] == "Travelers arrive soon"


@pytest.mark.parametrize(
    ("status", "days"),
    [(S.pending, 1), (S.cancelled, 1), (S.rejected, 1), (S.accepted, 2), (S.accepted, 0)],
)
async def test_other_bookings_are_not_reminded(
    db_session: AsyncSession,
    worker_sessions: Sessions,
    provider: User,
    traveler: User,
    status: BookingStatus,
    days: int,
) -> None:
    await _booking(db_session, traveler, provider, status, days)
    assert await scan_reminders(worker_sessions, utc_now()) == 0
    assert await _events(db_session) == []


async def test_a_completed_tour_without_a_review_is_asked_for_one_once(
    client: AsyncClient,
    db_session: AsyncSession,
    worker_sessions: Sessions,
    outbox: Any,
    drain: Drain,
    provider: User,
    traveler: User,
) -> None:
    booking = await _booking(db_session, traveler, provider, S.completed, -3)
    assert await scan_reminders(worker_sessions, utc_now()) == 1
    assert await scan_reminders(worker_sessions, utc_now()) == 0
    await drain()
    assert await _events(db_session) == [("ReviewReminderDue", f"ReviewReminderDue:{booking.id}")]
    [(to, subject, text)] = outbox
    assert to == MONA and "review" in subject.lower()
    assert f"/account/bookings/{booking.id}" in text
    [item] = await _inbox(client, traveler)
    assert (item["type"], item["category"]) == ("review_reminder", "reminders")
    assert await _inbox(client, provider) == []


async def test_no_review_reminder_when_reviewed_too_early_or_long_ago(
    db_session: AsyncSession, worker_sessions: Sessions, provider: User, traveler: User
) -> None:
    reviewed = await _booking(db_session, traveler, provider, S.completed, -3)
    await make_review(db_session, reviewed)
    await _booking(db_session, traveler, provider, S.completed, -2)
    # Never completed, and ended too long ago for the "it completes soon" note.
    await _booking(db_session, traveler, provider, S.accepted, -5)
    # Older than the events are kept: the event that says "already asked" may be gone.
    await _booking(db_session, traveler, provider, S.completed, -31)
    gone = await make_user(db_session, status=UserStatus.suspended)
    await _booking(db_session, gone, provider, S.completed, -3)
    assert await scan_reminders(worker_sessions, utc_now()) == 0
    await _booking(db_session, traveler, provider, S.completed, -30)
    assert await scan_reminders(worker_sessions, utc_now()) == 1


async def test_each_scan_has_a_limit_and_the_next_one_goes_on_after_it(
    db_session: AsyncSession,
    worker_sessions: Sessions,
    provider: User,
    traveler: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(integration, "REMINDER_BATCH", 2)
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    date = await make_tour_date(db_session, tour, days_from_now=1, capacity=20)
    for _ in range(5):
        await make_booking(db_session, traveler, tour, date, status=S.accepted)
    done = [await scan_reminders(worker_sessions, utc_now(), limit=3) for _ in range(3)]
    assert done == [3, 2, 0]
    assert await db_session.scalar(select(func.count()).select_from(OutboxEvent)) == 5


async def test_completing_a_booking_asks_the_traveler_for_a_review(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Any,
    drain: Drain,
    provider: User,
    traveler: User,
) -> None:
    booking = await _booking(db_session, traveler, provider, S.accepted, -1)
    r = await client.post(
        f"/api/v1/provider/bookings/{booking.id}/complete", headers=auth_headers(provider)
    )
    assert r.status_code == 200, r.text
    await drain()
    [(to, subject, text)] = outbox
    assert (to, subject) == (MONA, "How was your tour?")
    assert "Leave a review" in text and f"/account/bookings/{booking.id}" in text
    [item] = await _inbox(client, traveler)
    assert (item["type"], item["category"]) == ("booking_completed", "bookings")
    assert await _inbox(client, provider) == []


async def test_a_review_tells_the_provider(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Any,
    drain: Drain,
    provider: User,
    traveler: User,
) -> None:
    booking = await _booking(db_session, traveler, provider, S.completed, -1)
    r = await client.post(
        f"/api/v1/bookings/{booking.id}/reviews",
        headers=auth_headers(traveler),
        json={"rating": 4, "comment": "Lovely"},
    )
    assert r.status_code == 201, r.text
    await drain()
    [(to, subject, text)] = outbox
    assert (to, subject) == (OWNER, "You have a new review")
    assert "4 out of 5" in text and "Nile Cruise" in text and "Lovely" not in text
    [item] = await _inbox(client, provider)
    assert (item["type"], item["category"]) == ("review_submitted", "reviews")
    assert item["link"] == f"/provider/tours/{booking.tour_id}"
    assert await _inbox(client, traveler) == []


async def test_two_scans_at_once_remind_once(sessions: Sessions) -> None:
    async with sessions() as s:
        provider, traveler = await make_provider(s), await make_user(s)
        for _ in range(6):
            await _booking(s, traveler, provider, S.accepted, 1)
        await s.commit()
    now = utc_now()
    done = await asyncio.gather(scan_reminders(sessions, now), scan_reminders(sessions, now))
    assert sum(done) == 6
    async with sessions() as s:
        assert len(await _events(s)) == 6
