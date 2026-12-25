"""Prices that change while a tour is live: who may, what is logged, and what a booking costs."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.errors import AppError
from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking
from app.modules.bookings.schemas import BookingCreate
from app.modules.bookings.service import BookingService
from app.modules.tours.models import PriceChange, Tour, TourDate, TourDateStatus, TourStatus
from app.modules.tours.pricing import refresh_from_price
from app.modules.tours.schemas import TourDateUpdate
from app.modules.tours.service import TourService
from app.modules.users.models import User, UserRole
from tests.factories import make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

S = TourStatus
API = "/api/v1"


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


@pytest.fixture
async def tour(db_session: AsyncSession, provider: User) -> Tour:
    return await make_tour(db_session, provider, status=S.published)


@pytest.fixture
async def date(db_session: AsyncSession, tour: Tour) -> TourDate:
    return await make_tour_date(db_session, tour, days_from_now=30)


async def _set_price(client: AsyncClient, user: User, tour: Tour, price: Any) -> Response:
    return await client.put(
        f"{API}/provider/tours/{tour.id}/price",
        headers=auth_headers(user),
        json={"price_per_person": price},
    )


async def _edit_date(client: AsyncClient, user: User, date: TourDate, **body: Any) -> Response:
    return await client.patch(
        f"{API}/provider/tour-dates/{date.id}", headers=auth_headers(user), json=body
    )


async def _log(session: AsyncSession) -> list[tuple[Any, Any, Any]]:
    rows = await session.scalars(select(PriceChange).order_by(PriceChange.created_at))
    return [(r.tour_date_id, r.old_price, r.new_price) for r in rows]


async def _audit(session: AsyncSession) -> list[AuditEvent]:
    stmt = select(AuditEvent).where(AuditEvent.action.like("tour%")).order_by(AuditEvent.id)
    return list(await session.scalars(stmt))


async def _from_price(client: AsyncClient, tour: Tour) -> str:
    price: str = (await client.get(f"{API}/tours/{tour.id}")).json()["from_price"]
    return price


# --- changing prices -----------------------------------------------------------------


@pytest.mark.parametrize("status", TourStatus)
async def test_a_live_price_changes_without_a_new_approval(
    client: AsyncClient, db_session: AsyncSession, provider: User, status: TourStatus
) -> None:
    tour = await make_tour(db_session, provider, status=status)
    r = await _set_price(client, provider, tour, "60")
    if status in (S.pending_review, S.hidden, S.archived):
        assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_NOT_EDITABLE")
        assert (await _log(db_session), await _audit(db_session)) == ([], [])
        return
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["status"], body["price_per_person"], body["from_price"]) == (
        status,
        "60.00",
        "60.00",
    )
    assert await _log(db_session) == [(None, 50, 60)]
    assert (await db_session.scalars(select(PriceChange.actor_id))).all() == [provider.id]
    (event,) = await _audit(db_session)
    assert (event.action, event.entity_id, event.actor_id) == (
        "tour.price_changed",
        tour.id,
        provider.id,
    )
    assert event.changes == {"price_per_person": ["50.00", "60.00"]}


@pytest.mark.parametrize("price", [None, 0, -5, "10.999", "NaN", "1000000000", "abc"])
async def test_a_wrong_price_is_refused(
    client: AsyncClient, db_session: AsyncSession, provider: User, tour: Tour, price: Any
) -> None:
    assert (await _set_price(client, provider, tour, price)).status_code == 422
    assert await _log(db_session) == []


async def test_the_same_price_writes_nothing(
    client: AsyncClient, db_session: AsyncSession, provider: User, tour: Tour, date: TourDate
) -> None:
    assert (await _set_price(client, provider, tour, "50.0")).status_code == 200
    assert (await _edit_date(client, provider, date, price_per_person=None)).status_code == 200
    assert (await _log(db_session), await _audit(db_session)) == ([], [])


async def test_a_date_gets_and_loses_its_own_price(
    client: AsyncClient, db_session: AsyncSession, provider: User, tour: Tour, date: TourDate
) -> None:
    r = await _edit_date(client, provider, date, price_per_person=80)
    assert r.status_code == 200, r.text
    assert (r.json()["price_per_person"], r.json()["effective_price"]) == ("80.00", "80.00")
    assert await _from_price(client, tour) == "80.00"
    # Another change of the date leaves its price.
    r = await _edit_date(client, provider, date, capacity=20)
    assert r.json()["price_per_person"] == "80.00"
    r = await _edit_date(client, provider, date, price_per_person=None)
    assert (r.json()["price_per_person"], r.json()["effective_price"]) == (None, "50.00")
    assert await _from_price(client, tour) == "50.00"
    assert await _log(db_session) == [(date.id, None, 80), (date.id, 80, None)]
    events = await _audit(db_session)
    assert [(e.action, e.entity_id, e.changes) for e in events] == [
        ("tour_date.price_changed", date.id, {"price_per_person": [None, "80.00"]}),
        ("tour_date.price_changed", date.id, {"price_per_person": ["80.00", None]}),
    ]
    assert events[0].metadata_ == {"tour_id": str(tour.id)}


async def test_a_new_date_can_have_its_own_price(
    client: AsyncClient, db_session: AsyncSession, provider: User, tour: Tour
) -> None:
    url, h = f"{API}/provider/tours/{tour.id}/dates", auth_headers(provider)
    day = (utc_now() + timedelta(days=9)).date()
    body = {"date": day.isoformat(), "capacity": 5, "price_per_person": "35"}
    r = await client.post(url, headers=h, json=body)
    assert (r.status_code, r.json()["effective_price"]) == (201, "35.00"), r.text
    assert await _from_price(client, tour) == "35.00"
    listed = (await client.get(url, headers=h)).json()
    assert [(d["price_per_person"], d["effective_price"]) for d in listed] == [("35.00", "35.00")]
    assert await _log(db_session) == []  # its first price is not a change


async def test_closing_the_cheapest_date_moves_the_from_price(
    client: AsyncClient, db_session: AsyncSession, provider: User, tour: Tour, date: TourDate
) -> None:
    cheap = await make_tour_date(
        db_session, tour, days_from_now=5, reserved=9, price_per_person=Decimal(40)
    )
    await _edit_date(client, provider, date, price_per_person=70)
    assert await _from_price(client, tour) == "40.00"
    await _edit_date(client, provider, cheap, status="closed")
    assert await _from_price(client, tour) == "70.00"
    await _edit_date(client, provider, cheap, status="open")
    assert await _from_price(client, tour) == "40.00"
    await _edit_date(client, provider, cheap, capacity=9)  # as many as are taken: sold out
    assert await _from_price(client, tour) == "70.00"


async def test_a_started_date_keeps_its_price(
    client: AsyncClient, db_session: AsyncSession, provider: User, tour: Tour
) -> None:
    date = await make_tour_date(db_session, tour, days_from_now=-1, price_per_person=Decimal(80))
    for price in (90, None):
        r = await _edit_date(client, provider, date, price_per_person=price)
        assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_DATE_PASSED")
    assert await _log(db_session) == []


async def test_a_closed_date_can_be_priced_before_it_opens(
    client: AsyncClient, db_session: AsyncSession, provider: User, tour: Tour
) -> None:
    date = await make_tour_date(db_session, tour, status=TourDateStatus.closed)
    r = await _edit_date(client, provider, date, price_per_person=30)
    assert r.json()["effective_price"] == "30.00"
    assert await _from_price(client, tour) == "50.00"


async def test_another_providers_tour_and_date_are_404(
    client: AsyncClient, db_session: AsyncSession, tour: Tour, date: TourDate
) -> None:
    other = await make_provider(db_session)
    assert (await _set_price(client, other, tour, 60)).status_code == 404
    assert (await _edit_date(client, other, date, price_per_person=60)).status_code == 404
    traveler = await make_user(db_session)
    assert (await _set_price(client, traveler, tour, 60)).status_code == 403
    assert await _log(db_session) == []


async def test_editing_an_offline_tour_logs_its_price(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    """Once travelers have seen a price. Trying prices in a draft is nobody's history."""
    draft = await make_tour(db_session, provider)
    offline = await make_tour(
        db_session, provider, status=S.unpublished, published_at=utc_now() - timedelta(days=9)
    )
    for tour in (draft, offline):
        r = await client.patch(
            f"{API}/provider/tours/{tour.id}",
            headers=auth_headers(provider),
            json={"title": "New name", "price_per_person": 65},
        )
        assert (r.json()["price_per_person"], r.json()["from_price"]) == ("65.00", "65.00")
    rows = (await db_session.scalars(select(PriceChange))).all()
    assert [(r.tour_id, r.old_price, r.new_price) for r in rows] == [(offline.id, 50, 65)]
    assert [e.action for e in await _audit(db_session)] == ["tour.price_changed"]


async def test_publishing_again_brings_the_from_price_up_to_date(
    client: AsyncClient, db_session: AsyncSession, provider: User, tour: Tour
) -> None:
    cheap = await make_tour_date(db_session, tour, days_from_now=5, price_per_person=Decimal(40))
    await refresh_from_price(db_session, tour, utc_now())
    admin = await make_user(db_session, role=UserRole.admin)
    mine, theirs = f"{API}/provider/tours/{tour.id}", f"{API}/admin/tours/{tour.id}"
    r = await client.post(f"{mine}/unpublish", headers=auth_headers(provider))
    assert r.json()["from_price"] == "40.00"
    cheap.reserved_capacity = cheap.capacity  # the last places went to a booking
    await db_session.flush()
    await client.post(f"{mine}/submit-review", headers=auth_headers(provider))
    r = await client.post(f"{theirs}/approve", headers=auth_headers(admin))
    assert (r.status_code, r.json()["from_price"]) == (200, "50.00")


async def test_an_admin_who_moves_a_date_keeps_the_from_price_right(
    client: AsyncClient, db_session: AsyncSession, tour: Tour
) -> None:
    date = await make_tour_date(db_session, tour, days_from_now=5, price_per_person=Decimal(40))
    assert tour.from_price is None
    admin = await make_user(db_session, role=UserRole.admin)
    r = await client.patch(
        f"{API}/admin/tours/{tour.id}/dates/{date.id}",
        headers=auth_headers(admin),
        json={"start_time": "10:00"},
    )
    assert (r.status_code, r.json()["effective_price"]) == (200, "40.00"), r.text
    assert await _from_price(client, tour) == "40.00"


# --- booking at a price --------------------------------------------------------------


def _request(tour: Tour, date: TourDate, seen: str | None = None) -> dict[str, Any]:
    body = {
        "tour_id": str(tour.id),
        "tour_date_id": str(date.id),
        "number_of_travelers": 2,
        "contact_name": "Mona",
        "contact_email": "mona@example.com",
    }
    return body | ({"price_per_person": seen} if seen else {})


async def _book(client: AsyncClient, user: User, body: dict[str, Any], **headers: str) -> Response:
    return await client.post(f"{API}/bookings", headers=auth_headers(user) | headers, json=body)


@pytest.mark.parametrize("seen", ["80.00", None])
async def test_a_booking_costs_what_its_date_costs(
    client: AsyncClient, db_session: AsyncSession, tour: Tour, seen: str | None
) -> None:
    date = await make_tour_date(db_session, tour, price_per_person=Decimal(80))
    r = await _book(client, await make_user(db_session), _request(tour, date, seen))
    assert r.status_code == 201, r.text
    assert (r.json()["unit_price"], r.json()["total_price"]) == ("80.00", "160.00")


async def test_a_traveler_who_saw_the_tours_price_is_told_the_dates(
    client: AsyncClient, db_session: AsyncSession, tour: Tour
) -> None:
    date = await make_tour_date(db_session, tour, price_per_person=Decimal(80))
    r = await _book(client, await make_user(db_session), _request(tour, date, "50.00"))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "PRICE_CHANGED")
    assert r.json()["error"]["details"] == {"price_per_person": "80.00", "currency": "USD"}
    await db_session.refresh(date)
    assert date.reserved_capacity == 0
    assert (await db_session.scalars(select(Booking))).all() == []


async def test_a_booking_keeps_its_price_after_a_change(
    client: AsyncClient, db_session: AsyncSession, provider: User, tour: Tour, date: TourDate
) -> None:
    traveler = await make_user(db_session)
    made = (await _book(client, traveler, _request(tour, date, "50.00"))).json()
    await _set_price(client, provider, tour, 60)
    await _edit_date(client, provider, date, price_per_person=70)
    r = await client.get(f"{API}/bookings/{made['id']}", headers=auth_headers(traveler))
    assert (r.json()["unit_price"], r.json()["total_price"]) == ("50.00", "100.00")


async def test_a_repeated_request_after_a_price_change_returns_the_booking(
    client: AsyncClient, db_session: AsyncSession, provider: User, tour: Tour, date: TourDate
) -> None:
    traveler, key = await make_user(db_session), {"Idempotency-Key": "k1"}
    first = await _book(client, traveler, _request(tour, date, "50.00"), **key)
    await _edit_date(client, provider, date, price_per_person=70)
    again = await _book(client, traveler, _request(tour, date, "50.00"), **key)
    assert (again.status_code, again.json()["id"]) == (201, first.json()["id"])
    other = await _book(client, traveler, _request(tour, date, "70.00"), **key)
    assert (other.status_code, other.json()["error"]["code"]) == (409, "IDEMPOTENCY_CONFLICT")


Sessions = async_sessionmaker[AsyncSession]


async def test_prices_change_while_travelers_book(sessions: Sessions) -> None:
    async with sessions() as s:
        provider = await make_provider(s)
        tour = await make_tour(s, provider, status=S.published)
        date = await make_tour_date(s, tour, days_from_now=30, capacity=100)
        await s.commit()

    async def book(user: User, seen: str) -> tuple[str, str]:
        body = BookingCreate.model_validate(_request(tour, date, seen))
        async with sessions() as s:
            try:
                made = await BookingService(s).create(user, body, None)
            except AppError as exc:
                return seen, exc.code
            assert made.total_price == 2 * made.unit_price
            return seen, str(made.unit_price)

    async def change(price: str, of_date: bool) -> None:
        async with sessions() as s:
            service = TourService(s)
            if of_date:
                body = TourDateUpdate(price_per_person=Decimal(price))
                await service.update_date(provider, date.id, body)
            else:
                await service.set_price(provider, tour.id, Decimal(price))

    before = "50.00"
    for after, of_date in (("60.00", False), ("70.00", True), ("80.00", True)):
        async with sessions() as s:  # new ones each time: nobody may request a date twice
            travelers = [await make_user(s) for _ in range(6)]
            await s.commit()
        *results, _ = await asyncio.gather(
            *(book(t, before if i % 2 else after) for i, t in enumerate(travelers)),
            change(after, of_date),
        )
        for seen, got in results:
            assert got in (seen, "PRICE_CHANGED")
        before = after
    async with sessions() as s:
        fresh = await s.get_one(TourDate, date.id)
        booked = (await s.scalars(select(Booking))).all()
        assert fresh.reserved_capacity == 2 * len(booked)
