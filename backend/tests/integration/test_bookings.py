from datetime import UTC, datetime, time
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.tours.models import Tour, TourDate, TourDateStatus, TourStatus
from app.modules.tours.times import place
from app.modules.users.models import ApprovalStatus, User, UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

URL = "/api/v1/bookings"
MINE = "/api/v1/me/bookings"


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(db_session)


@pytest.fixture
async def tour(db_session: AsyncSession) -> Tour:
    provider = await make_provider(db_session, business_name="Nile Tours")
    assert provider.provider_profile is not None
    provider.provider_profile.contact_email = "office@nile.example.com"
    provider.provider_profile.phone = "+20999999"
    return await make_tour(db_session, provider, status=TourStatus.published)


@pytest.fixture
async def date(db_session: AsyncSession, tour: Tour) -> TourDate:
    return await make_tour_date(db_session, tour, capacity=10)


def _body(tour: Tour, date: TourDate, **changes: Any) -> dict[str, Any]:
    return {
        "tour_id": str(tour.id),
        "tour_date_id": str(date.id),
        "number_of_travelers": 3,
        "contact_name": "Mona Adel",
        "contact_email": "mona@example.com",
        "contact_phone": "+201000000",
        "traveler_note": "One vegetarian, please.",
        **changes,
    }


async def _reserved(session: AsyncSession, date: TourDate) -> int:
    await session.refresh(date)
    return date.reserved_capacity


async def test_the_price_must_be_the_one_the_traveler_saw(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour, date: TourDate
) -> None:
    h = auth_headers(traveler)
    r = await client.post(URL, headers=h, json=_body(tour, date, price_per_person="45.00"))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "PRICE_CHANGED")
    assert r.json()["error"]["details"] == {"price_per_person": "50.00", "currency": "USD"}
    assert await _reserved(db_session, date) == 0
    h |= {"Idempotency-Key": "seen"}
    body = _body(tour, date, price_per_person="50.00")
    first = await client.post(URL, headers=h, json=body)
    assert first.status_code == 201, first.text
    # The same request again is the same booking, whatever the tour costs now.
    tour.price_per_person = Decimal("60.00")
    await db_session.commit()
    assert (await client.post(URL, headers=h, json=body)).json()["id"] == first.json()["id"]
    r = await client.post(URL, headers=h, json=body | {"price_per_person": "60.00"})
    assert r.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


async def test_one_waiting_request_per_date(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour, date: TourDate
) -> None:
    h = auth_headers(traveler)
    first = await client.post(URL, headers=h, json=_body(tour, date))
    r = await client.post(URL, headers=h, json=_body(tour, date, number_of_travelers=1))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "DATE_ALREADY_REQUESTED")
    assert r.json()["error"]["details"] == {"booking_id": first.json()["id"]}
    assert await _reserved(db_session, date) == 3
    r = await client.post(f"{URL}/{first.json()['id']}/cancel", headers=h, json={})
    assert r.status_code == 200
    r = await client.post(URL, headers=h, json=_body(tour, date, number_of_travelers=1))
    assert r.status_code == 201


async def test_create_reserves_places_and_keeps_the_price(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour, date: TourDate
) -> None:
    h = auth_headers(traveler)
    r = await client.post(URL, headers=h, json=_body(tour, date))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "pending"
    assert (body["unit_price"], body["total_price"], body["currency"]) == ("50.00", "150.00", "USD")
    assert body["date"] == date.date.isoformat()
    assert body["tour"] == {"id": str(tour.id), "title": tour.title, "slug": tour.slug}
    assert body["provider"] == {
        "id": str(tour.provider_id),
        "business_name": "Nile Tours",
        "contact_email": None,
        "phone": None,
    }
    assert body["traveler_note"] == "One vegetarian, please."
    assert "idempotency_key" not in body
    assert await _reserved(db_session, date) == 3

    tour.price_per_person = Decimal("99.00")
    await db_session.flush()
    r = await client.get(f"{URL}/{body['id']}", headers=h)
    assert r.json() == body
    for secret in ("office@nile", "+20999999"):
        assert secret not in r.text

    stmt = select(AuditEvent).where(AuditEvent.action == "booking.created")
    event = (await db_session.execute(stmt)).scalar_one()
    assert (str(event.entity_id), event.actor_id) == (body["id"], traveler.id)
    assert event.changes == {"status": [None, "pending"]}
    assert event.metadata_ == {"travelers": 3}


async def test_contact_phone_and_note_are_optional(
    client: AsyncClient, traveler: User, tour: Tour, date: TourDate
) -> None:
    body = _body(tour, date)
    del body["contact_phone"], body["traveler_note"]
    r = await client.post(URL, headers=auth_headers(traveler), json=body)
    assert r.status_code == 201
    assert (r.json()["contact_phone"], r.json()["traveler_note"]) == (None, None)


async def test_only_public_tours_and_their_own_dates(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour, date: TourDate
) -> None:
    provider = await make_provider(db_session)
    blocked = await make_provider(db_session, approval_status=ApprovalStatus.suspended)
    cases = [(tour, None), (None, date)]
    for status in TourStatus:
        owner = blocked if status is TourStatus.published else provider
        other = await make_tour(db_session, owner, status=status)
        other_date = await make_tour_date(db_session, other)
        cases += [(other, other_date), (tour, other_date)]
    for case_tour, case_date in cases:
        body = _body(tour, date)
        body["tour_id"] = str(case_tour.id if case_tour else uuid7())
        body["tour_date_id"] = str(case_date.id if case_date else uuid7())
        r = await client.post(URL, headers=auth_headers(traveler), json=body)
        assert r.status_code == 404, r.text
        if case_date:
            assert await _reserved(db_session, case_date) == 0
    count = (await db_session.execute(select(func.count()).select_from(Booking))).scalar_one()
    assert count == 0


async def test_closed_and_past_dates(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour
) -> None:
    h = auth_headers(traveler)
    closed = await make_tour_date(db_session, tour, status=TourDateStatus.closed)
    past = await make_tour_date(db_session, tour, days_from_now=-1)
    started = await make_tour_date(db_session, tour, days_from_now=0)  # 00:00 UTC today
    for item in (closed, past, started):
        r = await client.post(URL, headers=h, json=_body(tour, item))
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "TOUR_DATE_UNAVAILABLE"
    # The same day starting later can still be booked, until its start.
    started.start_time = time(23, 59)
    place(started, tour)
    await db_session.flush()
    if started.starts_at > datetime.now(UTC):
        assert (await client.post(URL, headers=h, json=_body(tour, started))).status_code == 201


async def test_group_size_and_capacity(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour
) -> None:
    h = auth_headers(traveler)  # the tour takes groups of up to 10
    date = await make_tour_date(db_session, tour, capacity=20, reserved=12)
    r = await client.post(URL, headers=h, json=_body(tour, date, number_of_travelers=11))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "GROUP_TOO_LARGE"
    assert r.json()["error"]["details"] == {"requested": 11, "max_group_size": 10}
    r = await client.post(URL, headers=h, json=_body(tour, date, number_of_travelers=9))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INSUFFICIENT_CAPACITY"
    assert r.json()["error"]["details"] == {"requested": 9, "available": 8}
    r = await client.post(URL, headers=h, json=_body(tour, date, number_of_travelers=8))
    assert r.status_code == 201
    assert await _reserved(db_session, date) == 20


@pytest.mark.parametrize(
    "change",
    [
        {"number_of_travelers": 0},
        {"number_of_travelers": 10**12},
        {"contact_email": "nope"},
        {"contact_name": "  "},
        {"contact_name": "a\x00b"},
        {"traveler_note": "a\x00b"},
        {"traveler_note": "x" * 2001},
        {"status": "accepted"},
        {"total_price": "1.00"},
        {"traveler_id": str(uuid7())},
    ],
)
async def test_invalid_bodies(
    client: AsyncClient, traveler: User, tour: Tour, date: TourDate, change: dict[str, Any]
) -> None:
    r = await client.post(URL, headers=auth_headers(traveler), json=_body(tour, date, **change))
    assert r.status_code == 422, r.text


async def test_only_travelers_use_traveler_routes(
    client: AsyncClient, db_session: AsyncSession, tour: Tour, date: TourDate
) -> None:
    provider = await make_provider(db_session)
    admin = await make_user(db_session, role=UserRole.admin)
    calls: list[tuple[str, str, Any]] = [
        ("POST", URL, _body(tour, date)),
        ("GET", MINE, None),
        ("GET", f"{URL}/{uuid7()}", None),
    ]
    for method, url, body in calls:
        for user in (provider, admin):
            r = await client.request(method, url, headers=auth_headers(user), json=body)
            assert r.status_code == 403
        assert (await client.request(method, url, json=body)).status_code == 401


async def test_travelers_see_only_their_own(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour, date: TourDate
) -> None:
    mine = [
        await make_booking(db_session, traveler, tour, date, status=s, travelers=1)
        for s in (BookingStatus.pending, BookingStatus.accepted, BookingStatus.pending)
    ]
    foreign = await make_booking(db_session, await make_user(db_session), tour, date)
    h = auth_headers(traveler)
    first = (await client.get(MINE, headers=h, params={"limit": 2})).json()
    assert [b["id"] for b in first["items"]] == [str(mine[2].id), str(mine[1].id)]
    cursor = first["page"]["next_cursor"]
    second = (await client.get(MINE, headers=h, params={"limit": 2, "cursor": cursor})).json()
    assert [b["id"] for b in second["items"]] == [str(mine[0].id)]
    assert second["page"]["next_cursor"] is None
    accepted = (await client.get(MINE, headers=h, params={"status": "accepted"})).json()
    assert [b["id"] for b in accepted["items"]] == [str(mine[1].id)]
    for booking_id in (foreign.id, uuid7()):
        assert (await client.get(f"{URL}/{booking_id}", headers=h)).status_code == 404


async def test_idempotency_key_returns_the_first_booking(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour, date: TourDate
) -> None:
    h = {**auth_headers(traveler), "Idempotency-Key": "click-1"}
    first = await client.post(URL, headers=h, json=_body(tour, date))
    assert first.status_code == 201
    date.reserved_capacity = date.capacity  # full by now, and no longer public
    tour.status = TourStatus.unpublished
    await db_session.flush()
    again = await client.post(URL, headers=h, json=_body(tour, date))
    assert (again.status_code, again.json()) == (201, first.json())
    count = (await db_session.execute(select(func.count()).select_from(Booking))).scalar_one()
    assert count == 1


@pytest.mark.parametrize(
    "change",
    [
        {"number_of_travelers": 2},
        {"contact_email": "other@example.com"},
        {"contact_phone": None},
        {"traveler_note": "Something else"},
        {"tour_date_id": str(uuid7())},
        {"tour_id": str(uuid7())},
    ],
)
async def test_idempotency_key_with_another_body(
    client: AsyncClient, traveler: User, tour: Tour, date: TourDate, change: dict[str, Any]
) -> None:
    h = {**auth_headers(traveler), "Idempotency-Key": "click-1"}
    assert (await client.post(URL, headers=h, json=_body(tour, date))).status_code == 201
    r = await client.post(URL, headers=h, json=_body(tour, date, **change))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


async def test_idempotency_keys_belong_to_one_traveler(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour, date: TourDate
) -> None:
    ids = set()
    for user in (traveler, await make_user(db_session)):
        h = {**auth_headers(user), "Idempotency-Key": "same"}
        ids.add((await client.post(URL, headers=h, json=_body(tour, date))).json()["id"])
    assert len(ids) == 2
    assert await _reserved(db_session, date) == 6


@pytest.mark.parametrize("key", ["", " ", "x" * 256, "é"])
async def test_bad_idempotency_keys(
    client: AsyncClient, traveler: User, tour: Tour, date: TourDate, key: str
) -> None:
    h = {**auth_headers(traveler), "Idempotency-Key": key}
    raw = {k: v.encode("latin-1") for k, v in h.items()}
    r = await client.post(URL, headers=raw, json=_body(tour, date))
    assert r.status_code == 422, r.text
