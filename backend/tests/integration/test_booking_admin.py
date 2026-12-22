from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import User, UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

S = BookingStatus
URL = "/api/v1/admin/bookings"


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session, business_name="Nile Tours")


async def _booking(
    session: AsyncSession,
    provider: User,
    *,
    status: S = S.pending,
    days: int = 7,
    tour_status: TourStatus = TourStatus.published,
    traveler: User | None = None,
) -> tuple[Booking, Tour, TourDate]:
    tour = await make_tour(session, provider, status=tour_status)
    date = await make_tour_date(session, tour, days_from_now=days, capacity=10)
    traveler = traveler or await make_user(session)
    booking = await make_booking(session, traveler, tour, date, status=status, travelers=3)
    return booking, tour, date


async def test_admin_sees_everything(
    client: AsyncClient, db_session: AsyncSession, admin: User, provider: User
) -> None:
    traveler = await make_user(db_session, email="login@example.com", name="Mona Login")
    booking, tour, _ = await _booking(db_session, provider, traveler=traveler)
    r = await client.get(f"{URL}/{booking.id}", headers=auth_headers(admin))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["traveler"] == {
        "id": str(traveler.id),
        "name": "Mona Login",
        "email": "login@example.com",
    }
    assert body["provider"] == {"id": str(tour.provider_id), "business_name": "Nile Tours"}
    assert (body["contact_email"], body["contact_phone"]) == ("mona@example.com", "+201000000")
    missing = await client.get(f"{URL}/{uuid7()}", headers=auth_headers(admin))
    assert missing.status_code == 404


async def test_admin_list_filters(
    client: AsyncClient, db_session: AsyncSession, admin: User, provider: User
) -> None:
    a, tour_a, date_a = await _booking(db_session, provider, days=3)
    b, _, date_b = await _booking(db_session, provider, days=5, status=S.accepted)
    c, tour_c, _ = await _booking(db_session, await make_provider(db_session), days=9)
    cases: list[tuple[dict[str, Any], list[Booking]]] = [
        ({}, [c, b, a]),
        ({"status": "accepted"}, [b]),
        ({"provider_id": str(tour_c.provider_id)}, [c]),
        ({"traveler_id": str(a.traveler_id)}, [a]),
        ({"tour_id": str(tour_a.id)}, [a]),
        ({"date_from": date_b.date.isoformat()}, [c, b]),
        ({"date_to": date_a.date.isoformat(), "provider_id": str(tour_a.provider_id)}, [a]),
    ]
    for params, expected in cases:
        r = await client.get(URL, headers=auth_headers(admin), params=params)
        assert [x["id"] for x in r.json()["items"]] == [str(x.id) for x in expected], params


async def test_admin_cancels_even_after_the_deadline(
    client: AsyncClient, db_session: AsyncSession, admin: User, provider: User
) -> None:
    booking, tour, date = await _booking(db_session, provider, days=0, status=S.accepted)
    r = await client.patch(
        f"{URL}/{booking.id}",
        headers=auth_headers(admin),
        json={"status": "cancelled", "reason": "Sandstorm"},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["cancellation_reason"]) == ("cancelled", "Sandstorm")
    await db_session.refresh(date)
    await db_session.refresh(tour)
    assert (date.reserved_capacity, tour.booking_count) == (0, 0)
    stmt = select(AuditEvent).where(AuditEvent.entity_id == booking.id)
    event = (await db_session.execute(stmt)).scalar_one()
    assert (event.action, event.actor_id) == ("booking.cancelled", admin.id)
    assert event.changes == {"status": ["accepted", "cancelled"]}
    assert (event.reason, event.note) == (None, None)  # typed: not copied
    assert event.metadata_ == {
        "cancelled_by": "admin",
        "penalty_percent": 0,
        "penalty_amount": "0.00",
    }


async def test_admin_completes_from_the_date_on(
    client: AsyncClient, db_session: AsyncSession, admin: User, provider: User
) -> None:
    for days, expected in ((1, 409), (0, 200), (-5, 200)):
        booking, _, _ = await _booking(db_session, provider, days=days, status=S.accepted)
        r = await client.patch(
            f"{URL}/{booking.id}", headers=auth_headers(admin), json={"status": "completed"}
        )
        assert r.status_code == expected, r.text


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"status": "accepted"},
        {"status": "cancelled"},
        {"status": "cancelled", "reason": " "},
        {"status": "completed", "reason": "why"},
        {"status": "completed", "total_price": "1.00"},
    ],
)
async def test_admin_update_bodies(
    client: AsyncClient,
    db_session: AsyncSession,
    admin: User,
    provider: User,
    body: dict[str, Any],
) -> None:
    booking, _, _ = await _booking(db_session, provider, status=S.accepted)
    r = await client.patch(f"{URL}/{booking.id}", headers=auth_headers(admin), json=body)
    assert r.status_code == 422, r.text


async def test_suspending_a_provider_rejects_pending_bookings(
    client: AsyncClient, db_session: AsyncSession, admin: User, provider: User
) -> None:
    live, tour, date = await _booking(db_session, provider)
    same_date = await make_booking(db_session, await make_user(db_session), tour, date, travelers=2)
    kept = await make_booking(
        db_session, await make_user(db_session), tour, date, status=S.accepted, travelers=1
    )
    hidden, _, hidden_date = await _booking(db_session, provider, tour_status=TourStatus.hidden)
    other, _, other_date = await _booking(db_session, await make_provider(db_session))
    assert provider.provider_profile is not None
    r = await client.post(
        f"/api/v1/admin/providers/{provider.provider_profile.id}/suspend",
        headers=auth_headers(admin),
    )
    assert r.status_code == 200, r.text

    rejected = [live, same_date, hidden]
    for booking in [*rejected, kept, other]:
        await db_session.refresh(booking)
    assert {b.status for b in rejected} == {S.rejected}
    assert all(b.provider_note for b in rejected)
    assert (kept.status, other.status) == (S.accepted, S.pending)
    for item, reserved in ((date, 1), (hidden_date, 0), (other_date, 3)):
        await db_session.refresh(item)
        assert item.reserved_capacity == reserved

    stmt = select(AuditEvent).where(AuditEvent.action == "provider.suspended")
    metadata = (await db_session.execute(stmt)).scalar_one().metadata_
    assert metadata is not None
    assert sorted(metadata["rejected_booking_ids"]) == sorted(str(b.id) for b in rejected)
    stmt = select(AuditEvent).where(AuditEvent.action == "booking.rejected")
    events = list((await db_session.execute(stmt)).scalars())
    assert {e.entity_id for e in events} == {b.id for b in rejected}
    assert all(
        (e.changes, e.reason) == ({"status": ["pending", "rejected"]}, "provider_suspended")
        for e in events
    )
