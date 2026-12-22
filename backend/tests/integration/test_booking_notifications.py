"""Booking changes reach the other side by email and in their inbox (spec D§8.3)."""

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.modules.bookings.closing import close_unanswered
from app.modules.bookings.models import BookingStatus
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import User
from tests.conftest import Drain
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

OWNER = "owner@nile.example.com"
MONA = "mona@example.com"


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session, email=OWNER)


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(db_session, email=MONA)


@pytest.fixture
async def tour(db_session: AsyncSession, provider: User) -> Tour:
    return await make_tour(db_session, provider, status=TourStatus.published)


@pytest.fixture
async def date(db_session: AsyncSession, tour: Tour) -> TourDate:
    return await make_tour_date(db_session, tour)


async def _inbox(client: AsyncClient, user: User) -> list[dict[str, Any]]:
    r = await client.get("/api/v1/notifications", headers=auth_headers(user))
    assert r.status_code == 200, r.text
    items: list[dict[str, Any]] = r.json()["items"]
    return items


@pytest.mark.parametrize("status", [BookingStatus.pending, BookingStatus.accepted])
async def test_a_travelers_cancellation_now_tells_the_provider(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Any,
    drain: Drain,
    provider: User,
    traveler: User,
    tour: Tour,
    date: TourDate,
    status: BookingStatus,
) -> None:
    booking = await make_booking(db_session, traveler, tour, date, status=status)
    r = await client.post(
        f"/api/v1/bookings/{booking.id}/cancel",
        headers=auth_headers(traveler),
        json={"reason": "Plans changed"},
    )
    assert r.status_code == 200, r.text
    await drain()
    # The traveler did it, so they get a receipt and no notice in their inbox.
    assert sorted(to for to, _, _ in outbox) == sorted([OWNER, traveler.email])
    [(subject, text)] = [(subject, text) for to, subject, text in outbox if to == OWNER]
    assert subject == "A booking was cancelled"
    assert "The places are free again." in text and "Reason: Plans changed" in text
    assert "Mona" not in text and MONA not in text
    [item] = await _inbox(client, provider)
    assert item["title"] == "A booking was cancelled"
    assert item["link"] == f"/provider/bookings/{booking.id}"
    assert await _inbox(client, traveler) == []


async def test_a_request_and_its_answer_reach_both_inboxes(
    client: AsyncClient,
    outbox: Any,
    drain: Drain,
    provider: User,
    traveler: User,
    tour: Tour,
    date: TourDate,
) -> None:
    body = {
        "tour_id": str(tour.id),
        "tour_date_id": str(date.id),
        "number_of_travelers": 2,
        "contact_name": "Mona Adel",
        "contact_email": MONA,
        "contact_phone": "+201000000",
    }
    r = await client.post("/api/v1/bookings", headers=auth_headers(traveler), json=body)
    assert r.status_code == 201, r.text
    booking_id = r.json()["id"]
    await drain()
    [request] = await _inbox(client, provider)
    assert (request["type"], request["category"]) == ("booking_created", "bookings")
    r = await client.post(
        f"/api/v1/provider/bookings/{booking_id}/accept", headers=auth_headers(provider)
    )
    assert r.status_code == 200, r.text
    await drain()
    [answer] = await _inbox(client, traveler)
    assert answer["title"] == "Booking accepted"
    assert answer["link"] == f"/account/bookings/{booking_id}"
    assert [(to, s) for to, s, _ in outbox] == [
        (OWNER, "New booking request"),
        (MONA, "Your booking request was accepted"),
    ]


async def test_an_expired_request_tells_both_sides(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Any,
    drain: Drain,
    provider: User,
    traveler: User,
    tour: Tour,
    date: TourDate,
) -> None:
    booking = await make_booking(db_session, traveler, tour, date)
    booking.created_at = utc_now() - timedelta(hours=49)
    await db_session.flush()
    sessions = async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    assert await close_unanswered(sessions) == [booking.id]
    await drain()
    [(to, subject, text)] = outbox  # the provider hears in the app only
    assert (to, subject) == (MONA, "Your booking request expired")
    assert "did not answer your booking request in time" in text
    [item] = await _inbox(client, traveler)
    assert item["title"] == "Booking request expired"
    assert item["link"] == f"/account/bookings/{booking.id}"
    [item] = await _inbox(client, provider)
    assert item["title"] == "You missed a booking request"
    assert item["link"] == f"/provider/bookings/{booking.id}"
    assert "Mona" not in item["body"] and MONA not in item["body"]
