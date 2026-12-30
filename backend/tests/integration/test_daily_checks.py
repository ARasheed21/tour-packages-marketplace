"""The daily looks at the database: how full it is, and whether the stored counts are right."""

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database_size import report_database_size
from app.modules.bookings.counts import report_wrong_counts
from app.modules.bookings.models import BookingStatus
from app.modules.tours.models import Tour, TourDate
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import alerts_wait

Sessions = async_sessionmaker[AsyncSession]
TOKEN = "t" * 40
MONDAY = datetime(2026, 12, 21, 12, tzinfo=UTC)
TUESDAY = datetime(2026, 12, 22, 12, tzinfo=UTC)


@pytest.fixture
def owner(app: FastAPI, outbox: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    app.state.error_alerts.to = "owner@example.com"
    return outbox


@pytest.fixture
def in_test(app: FastAPI) -> Sessions:
    found: Sessions = app.state.worker.sessions
    return found


# --- how full the database is --------------------------------------------------------------------


def _size(monkeypatch: pytest.MonkeyPatch, megabytes: int) -> None:
    async def size(_: Any) -> int:
        return megabytes * 1_000_000

    monkeypatch.setattr("app.core.database_size.database_bytes", size)


@pytest.mark.parametrize(
    ("used", "day", "emails"),
    [
        (699, MONDAY, 0),
        (700, MONDAY, 1),
        (700, TUESDAY, 0),  # early: once a week is enough
        (849, TUESDAY, 0),
        (850, TUESDAY, 1),  # late: every day
        (1100, TUESDAY, 1),
    ],
)
async def test_a_filling_database_is_reported_in_time(
    app: FastAPI,
    in_test: Sessions,
    owner: Any,
    monkeypatch: pytest.MonkeyPatch,
    used: int,
    day: datetime,
    emails: int,
) -> None:
    _size(monkeypatch, used)
    assert await report_database_size(in_test, app.state.error_alerts, 1000, day)
    assert len(owner) == emails
    if emails:
        assert f"{used} MB of 1000 MB" in owner[0][2]


async def test_the_real_size_is_read_and_a_limit_of_zero_turns_it_off(
    app: FastAPI, in_test: Sessions, owner: Any
) -> None:
    assert await report_database_size(in_test, app.state.error_alerts, 0, MONDAY)
    assert owner == []
    assert await report_database_size(in_test, app.state.error_alerts, 1, MONDAY)
    [(_, subject, _)] = owner
    assert "almost full" in subject


# --- the counts ----------------------------------------------------------------------------------


async def _booked(session: AsyncSession) -> tuple[Tour, TourDate]:
    """One booking in every state, two travelers each."""
    provider = await make_provider(session)
    tour = await make_tour(session, provider)
    date = await make_tour_date(session, tour, capacity=50)
    traveler = await make_user(session)
    for status in BookingStatus:
        await make_booking(session, traveler, tour, date, status=status)
    await make_tour_date(session, tour, days_from_now=9)  # nobody booked this one
    await session.commit()
    return tour, date


async def test_right_counts_are_not_reported(
    app: FastAPI, db_session: AsyncSession, in_test: Sessions, owner: Any
) -> None:
    await _booked(db_session)
    assert await report_wrong_counts(in_test, app.state.error_alerts) == (0, True)
    assert owner == []


async def test_wrong_counts_are_reported_with_where_they_are(
    app: FastAPI, db_session: AsyncSession, in_test: Sessions, owner: Any
) -> None:
    tour, date = await _booked(db_session)
    empty = await make_tour_date(db_session, tour, days_from_now=11, reserved=1)
    date.reserved_capacity -= 1
    tour.booking_count += 1
    await db_session.commit()
    assert await report_wrong_counts(in_test, app.state.error_alerts) == (3, True)
    [(_, _, text)] = owner
    assert all(str(row.id) in text for row in (tour, date, empty))


# --- once a day, in the scheduled run ------------------------------------------------------------


async def test_the_run_checks_once_a_day_and_again_if_the_email_failed(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    owner: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state.settings, "jobs_token", SecretStr(TOKEN))
    monkeypatch.setattr(app.state.settings, "database_limit_mb", 1)
    tour, _ = await _booked(db_session)
    tour.booking_count += 1
    await db_session.commit()

    async def tick() -> dict[str, int]:
        r = await client.post("/internal/tick", headers={"Authorization": f"Bearer {TOKEN}"})
        jobs: dict[str, int] = r.json()["jobs"]
        return jobs

    class Down:
        async def send(self, *_: Any) -> None:
            raise ConnectionError

    working = app.state.email_sender
    app.state.email_sender = Down()
    assert (await tick())["counts_wrong"] == 1
    assert owner == []
    app.state.email_sender = working
    await alerts_wait(db_session, app, 1800)
    assert (await tick())["counts_wrong"] == 1
    assert sorted(subject for _, subject, _ in owner) == [
        "Some booking counts are wrong",
        "The database is almost full",
    ]
    await alerts_wait(db_session, app, 7200)
    assert "counts_wrong" not in await tick()
    assert len(owner) == 2
