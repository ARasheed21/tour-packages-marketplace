"""What a traveler is told about the time limits of a booking."""

from datetime import UTC, datetime, time, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.bookings.models import BookingStatus
from app.modules.settings.service import load_settings
from app.modules.tours.models import TourStatus
from app.modules.users.models import UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text)


@pytest.mark.parametrize("status", list(BookingStatus))
async def test_deadlines_follow_status_and_settings(
    client: AsyncClient, db_session: AsyncSession, status: BookingStatus
) -> None:
    traveler = await make_user(db_session)
    tour = await make_tour(db_session, await make_provider(db_session), status=TourStatus.published)
    date = await make_tour_date(db_session, tour, capacity=10)
    booking = await make_booking(db_session, traveler, tour, date, status=status)
    starts = datetime.combine(date.date, time(), UTC)

    async def read() -> tuple[datetime | None, datetime | None]:
        r = await client.get("/api/v1/me/bookings", headers=auth_headers(traveler))
        (listed,) = r.json()["items"]
        r = await client.get(f"/api/v1/bookings/{booking.id}", headers=auth_headers(traveler))
        assert r.json() == listed
        cancel, answer = listed["cancellation_deadline"], listed["answer_due_at"]
        return cancel and _moment(cancel), answer and _moment(answer)

    can_end = status in (BookingStatus.pending, BookingStatus.accepted)
    waits = status is BookingStatus.pending
    settings = await load_settings(db_session)
    assert await read() == (
        starts - timedelta(hours=settings.cancellation_cutoff_hours) if can_end else None,
        booking.created_at + timedelta(hours=settings.pending_booking_expiry_hours)
        if waits
        else None,
    )

    admin = await make_user(db_session, role=UserRole.admin)
    r = await client.patch(
        "/api/v1/admin/settings",
        headers=auth_headers(admin),
        json={"cancellation_cutoff_hours": 72, "pending_booking_expiry_hours": 5},
    )
    assert r.status_code == 200, r.text
    assert await read() == (
        starts - timedelta(hours=72) if can_end else None,
        booking.created_at + timedelta(hours=5) if waits else None,
    )


async def test_answer_is_due_before_the_tour_starts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Nobody can accept a request once its tour has started, so 48 hours would be a lie."""
    traveler = await make_user(db_session)
    tour = await make_tour(
        db_session,
        await make_provider(db_session),
        status=TourStatus.published,
        time_zone="Africa/Cairo",
    )
    tomorrow = await make_tour_date(db_session, tour, days_from_now=1, start_time=time(9))
    booking = await make_booking(db_session, traveler, tour, tomorrow)
    r = await client.get(f"/api/v1/bookings/{booking.id}", headers=auth_headers(traveler))
    body = r.json()
    starts = datetime.combine(tomorrow.date, time(7), UTC)  # 09:00 in Cairo in winter
    assert _moment(body["answer_due_at"]) == starts
    assert _moment(body["starts_at"]) == starts
    assert (body["start_time"], body["time_zone"]) == ("09:00", "Africa/Cairo")
    # Accepted bookings can be cancelled until 24 hours before the start, in Cairo too.
    assert _moment(body["cancellation_deadline"]) == starts - timedelta(hours=24)


@pytest.mark.parametrize("status", list(BookingStatus))
async def test_provider_sees_until_when_to_answer(
    client: AsyncClient, db_session: AsyncSession, status: BookingStatus
) -> None:
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    date = await make_tour_date(db_session, tour)
    booking = await make_booking(db_session, await make_user(db_session), tour, date, status=status)
    r = await client.get("/api/v1/provider/bookings", headers=auth_headers(provider))
    (listed,) = r.json()["items"]
    r = await client.get(f"/api/v1/provider/bookings/{booking.id}", headers=auth_headers(provider))
    assert r.json() == listed
    if status is BookingStatus.pending:
        hours = (await load_settings(db_session)).pending_booking_expiry_hours
        assert _moment(listed["answer_due_at"]) == booking.created_at + timedelta(hours=hours)
    else:
        assert listed["answer_due_at"] is None
