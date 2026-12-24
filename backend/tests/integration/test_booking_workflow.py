from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.modules.audit.models import AuditEvent
from app.modules.bookings import workflow
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import ApprovalStatus, User
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

S = BookingStatus
MINE = "/api/v1/bookings"
PROVIDER = "/api/v1/provider/bookings"


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(db_session, email="private-login@example.com")


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


@pytest.fixture
async def tour(db_session: AsyncSession, provider: User) -> Tour:
    return await make_tour(db_session, provider, status=TourStatus.published)


async def _booking(
    session: AsyncSession, traveler: User, tour: Tour, days: int = 7, status: S = S.pending
) -> Booking:
    date = await make_tour_date(session, tour, days_from_now=days, capacity=10, reserved=1)
    return await make_booking(session, traveler, tour, date, status=status, travelers=3)


async def _counts(session: AsyncSession, booking: Booking) -> tuple[int, int]:
    """(places still reserved by this booking, the tour's booking_count)"""
    from app.modules.tours.models import TourDate

    date = await session.get(TourDate, booking.tour_date_id, populate_existing=True)
    tour = await session.get(Tour, booking.tour_id, populate_existing=True)
    assert date and tour
    return date.reserved_capacity - 1, tour.booking_count


async def _audit(session: AsyncSession, booking: Booking) -> list[tuple[str, Any]]:
    stmt = select(AuditEvent).where(AuditEvent.entity_id == booking.id).order_by(AuditEvent.id)
    return [(e.action, e.changes) for e in (await session.execute(stmt)).scalars()]


async def test_accept_then_complete(
    client: AsyncClient,
    db_session: AsyncSession,
    provider: User,
    traveler: User,
    tour: Tour,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    booking = await _booking(db_session, traveler, tour, days=1)
    await db_session.refresh(booking, ["tour_date"])
    starts, ends = booking.tour_date.starts_at, booking.tour_date.ends_at
    url, h = f"{PROVIDER}/{booking.id}", auth_headers(provider)
    # Up to a second before the start it can be accepted; once it has ended it can be completed.
    monkeypatch.setattr(workflow, "utc_now", lambda: starts - timedelta(seconds=1))
    r = await client.post(f"{url}/complete", headers=h)
    assert r.status_code == 409  # not accepted yet
    r = await client.post(f"{url}/accept", headers=h, json={"note": "See you at 8!"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["provider_note"]) == ("accepted", "See you at 8!")
    assert await _counts(db_session, booking) == (3, 1)
    r = await client.post(f"{url}/complete", headers=h)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_NOT_STARTED")
    for early in (starts, ends - timedelta(seconds=1)):
        monkeypatch.setattr(workflow, "utc_now", lambda now=early: now)
        r = await client.post(f"{url}/complete", headers=h)
        assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_NOT_ENDED")
    monkeypatch.setattr(workflow, "utc_now", lambda: ends)
    r = await client.post(f"{url}/complete", headers=h)
    assert (r.status_code, r.json()["status"]) == (200, "completed")
    assert r.json()["provider_note"] == "See you at 8!"
    assert await _counts(db_session, booking) == (3, 1)
    assert await _audit(db_session, booking) == [
        ("booking.accepted", {"status": ["pending", "accepted"]}),
        ("booking.completed", {"status": ["accepted", "completed"]}),
    ]


async def test_accept_needs_no_body(
    client: AsyncClient, db_session: AsyncSession, provider: User, traveler: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    r = await client.post(f"{PROVIDER}/{booking.id}/accept", headers=auth_headers(provider))
    assert (r.status_code, r.json()["provider_note"]) == (200, None)


async def test_reject_needs_a_note_and_releases_places(
    client: AsyncClient, db_session: AsyncSession, provider: User, traveler: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    url, h = f"{PROVIDER}/{booking.id}/reject", auth_headers(provider)
    for bad in ({}, {"note": " "}, {"note": "a\x00"}):
        assert (await client.post(url, headers=h, json=bad)).status_code == 422
    r = await client.post(url, headers=h, json={"note": "The boat is being repaired."})
    assert (r.status_code, r.json()["status"]) == (200, "rejected")
    assert await _counts(db_session, booking) == (0, 0)
    seen = await client.get(f"{MINE}/{booking.id}", headers=auth_headers(traveler))
    assert seen.json()["provider_note"] == "The boat is being repaired."
    r = await client.post(url, headers=h, json={"note": "Again"})  # places are released only once
    assert r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    assert await _counts(db_session, booking) == (0, 0)


async def test_dates_limit_accept_and_complete(
    client: AsyncClient, db_session: AsyncSession, provider: User, traveler: User, tour: Tour
) -> None:
    h = auth_headers(provider)
    past = await _booking(db_session, traveler, tour, days=0)  # started at 00:00 UTC
    r = await client.post(f"{PROVIDER}/{past.id}/accept", headers=h)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_DATE_PASSED")
    r = await client.post(f"{PROVIDER}/{past.id}/reject", headers=h, json={"note": "Too late"})
    assert r.status_code == 200
    tomorrow = await _booking(db_session, traveler, tour, days=1, status=S.accepted)
    r = await client.post(f"{PROVIDER}/{tomorrow.id}/complete", headers=h)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_NOT_STARTED")


async def test_traveler_cancels(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour
) -> None:
    h = auth_headers(traveler)
    pending = await _booking(db_session, traveler, tour, days=1)  # any time while pending
    r = await client.post(f"{MINE}/{pending.id}/cancel", headers=h)
    assert (r.status_code, r.json()["status"]) == (200, "cancelled")
    assert r.json()["cancelled_at"] is not None
    assert await _counts(db_session, pending) == (0, 0)

    accepted = await _booking(db_session, traveler, tour, days=2, status=S.accepted)
    assert await _counts(db_session, accepted) == (3, 1)
    r = await client.post(f"{MINE}/{accepted.id}/cancel", headers=h, json={"reason": "I am ill"})
    assert (r.status_code, r.json()["cancellation_reason"]) == (200, "I am ill")
    assert await _counts(db_session, accepted) == (0, 0)
    assert await _audit(db_session, accepted) == [
        ("booking.cancelled", {"status": ["accepted", "cancelled"]})
    ]


@pytest.mark.parametrize(("seconds_before", "status"), [(1, 200), (0, 409)])
async def test_an_accepted_booking_can_be_cancelled_until_the_start(
    client: AsyncClient,
    db_session: AsyncSession,
    traveler: User,
    tour: Tour,
    monkeypatch: pytest.MonkeyPatch,
    seconds_before: int,
    status: int,
) -> None:
    booking = await _booking(db_session, traveler, tour, status=S.accepted)
    await db_session.refresh(booking, ["tour_date"])
    starts = booking.tour_date.starts_at
    monkeypatch.setattr(workflow, "utc_now", lambda: starts - timedelta(seconds=seconds_before))
    r = await client.post(
        f"{MINE}/{booking.id}/cancel",
        headers=auth_headers(traveler),
        json={"confirmed_penalty": "150.00"},
    )
    assert r.status_code == status
    if status == 409:
        error = r.json()["error"]
        assert error["code"] == "CANCELLATION_WINDOW_CLOSED"
        assert error["details"] == {"deadline": starts.isoformat().replace("+00:00", "Z")}
        assert await _counts(db_session, booking) == (3, 1)


async def test_contact_details_follow_the_status(
    client: AsyncClient, db_session: AsyncSession, provider: User, traveler: User, tour: Tour
) -> None:
    h = auth_headers(provider)
    for offset, status in enumerate(S):
        booking = await _booking(db_session, traveler, tour, days=20 + offset, status=status)
        for r in (
            await client.get(f"{PROVIDER}/{booking.id}", headers=h),
            await client.get(PROVIDER, headers=h, params={"limit": 1}),
        ):
            body = r.json().get("items", [r.json()])[0]
            assert (body["id"], body["contact_name"]) == (str(booking.id), "Mona Adel")
            shown = status in (S.accepted, S.completed, S.no_show)
            assert (body["contact_email"], body["contact_phone"]) == (
                ("mona@example.com", "+201000000") if shown else (None, None)
            )
            assert "private-login@example.com" not in r.text
        await db_session.refresh(tour)


async def test_foreign_bookings_are_404(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    stranger = auth_headers(await make_user(db_session))
    other = auth_headers(await make_provider(db_session))
    for booking_id in (booking.id, uuid7()):
        r = await client.post(f"{MINE}/{booking_id}/cancel", headers=stranger)
        assert r.status_code == 404
        assert (await client.get(f"{PROVIDER}/{booking_id}", headers=other)).status_code == 404
        for action in ("accept", "reject", "complete"):
            r = await client.post(
                f"{PROVIDER}/{booking_id}/{action}", headers=other, json={"note": "x"}
            )
            assert r.status_code == 404
    assert (await client.get(PROVIDER, headers=other)).json()["items"] == []
    assert await _counts(db_session, booking) == (3, 0)


async def test_suspended_provider_reads_but_cannot_act(
    client: AsyncClient, db_session: AsyncSession, traveler: User
) -> None:
    blocked = await make_provider(db_session, approval_status=ApprovalStatus.suspended)
    tour = await make_tour(db_session, blocked)
    booking = await _booking(db_session, traveler, tour, days=0, status=S.accepted)
    h = auth_headers(blocked)
    assert (await client.get(f"{PROVIDER}/{booking.id}", headers=h)).status_code == 200
    r = await client.post(f"{PROVIDER}/{booking.id}/complete", headers=h)
    assert r.json()["error"]["code"] == "PROVIDER_SUSPENDED"


async def test_provider_list_filters(
    client: AsyncClient, db_session: AsyncSession, provider: User, traveler: User, tour: Tour
) -> None:
    second = await make_tour(db_session, provider, status=TourStatus.published)
    a = await _booking(db_session, traveler, tour, days=3)
    b = await _booking(db_session, traveler, tour, days=5, status=S.accepted)
    c = await _booking(db_session, traveler, second, days=8)
    for item in (a, b):
        await db_session.refresh(item, ["tour_date"])
    cases: list[tuple[dict[str, Any], list[Booking]]] = [
        ({}, [c, b, a]),
        ({"status": "accepted"}, [b]),
        ({"tour_id": str(second.id)}, [c]),
        ({"date_from": a.date.isoformat(), "date_to": b.date.isoformat()}, [b, a]),
        ({"date_from": b.date.isoformat()}, [c, b]),
        ({"date_to": a.date.isoformat(), "status": "accepted"}, []),
    ]
    for params, expected in cases:
        r = await client.get(PROVIDER, headers=auth_headers(provider), params=params)
        assert [x["id"] for x in r.json()["items"]] == [str(x.id) for x in expected], params
    for bad in ({"date_from": "soon"}, {"status": "gone"}, {"cursor": "!!"}):
        r = await client.get(PROVIDER, headers=auth_headers(provider), params=bad)
        assert r.status_code == 422
