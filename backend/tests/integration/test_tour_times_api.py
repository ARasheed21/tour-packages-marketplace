"""Time zones and start times through the API (booking design B§7, phase B2)."""

from datetime import date, datetime, time, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now, utc_today
from app.core.outbox import OutboxEvent
from app.modules.audit.models import AuditEvent
from app.modules.bookings.closing import close_unanswered
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import User, UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

TOURS = "/api/v1/provider/tours"
DATES = "/api/v1/provider/tour-dates"
ADMIN = "/api/v1/admin/tours"
S = BookingStatus


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


def _day(offset: int) -> date:
    return utc_today() + timedelta(days=offset)


async def _cairo_tour(session: AsyncSession, provider: User, **fields: Any) -> Tour:
    return await make_tour(
        session, provider, time_zone="Africa/Cairo", default_start_time=time(10), **fields
    )


async def test_a_tour_takes_only_known_zones(client: AsyncClient, provider: User) -> None:
    h = auth_headers(provider)
    r = await client.post(TOURS, headers=h, json={"title": "Nile", "time_zone": "Cairo"})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "INVALID_TIME_ZONE")
    r = await client.post(
        TOURS,
        headers=h,
        json={"title": "Nile", "time_zone": "Africa/Cairo", "default_start_time": "07:30"},
    )
    assert r.status_code == 201, r.text
    assert (r.json()["time_zone"], r.json()["default_start_time"]) == ("Africa/Cairo", "07:30")
    tour_id = r.json()["id"]
    for bad in ("7:30", "07:30:15", "25:00", "07:30+02:00"):
        r = await client.patch(f"{TOURS}/{tour_id}", headers=h, json={"default_start_time": bad})
        assert r.status_code == 422, bad
    r = await client.patch(f"{TOURS}/{tour_id}", headers=h, json={"time_zone": "Mars/Base"})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "INVALID_TIME_ZONE")


async def test_dates_need_the_tours_zone(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider, time_zone=None)
    r = await client.post(
        f"{TOURS}/{tour.id}/dates",
        headers=auth_headers(provider),
        json={"date": _day(5).isoformat(), "capacity": 5},
    )
    assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_TIME_ZONE_MISSING")


async def test_a_date_starts_at_its_local_time(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await _cairo_tour(db_session, provider, duration_days=2)
    h = auth_headers(provider)
    day = date(utc_today().year + 1, 1, 10)  # winter: Cairo is UTC+2
    r = await client.post(
        f"{TOURS}/{tour.id}/dates", headers=h, json={"date": day.isoformat(), "capacity": 5}
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["start_time"], body["time_zone"]) == ("10:00", "Africa/Cairo")  # the tour's
    assert body["starts_at"] == f"{day.isoformat()}T08:00:00Z"
    assert body["ends_at"] == f"{(day + timedelta(days=1)).isoformat()}T22:00:00Z"
    r = await client.patch(f"{DATES}/{body['id']}", headers=h, json={"start_time": "06:15"})
    assert r.status_code == 200, r.text
    assert r.json()["starts_at"] == f"{day.isoformat()}T04:15:00Z"


async def test_a_time_the_clocks_skip_is_refused(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider, time_zone="America/New_York")
    year = utc_today().year + 1
    second_sunday = next(
        day for day in (date(year, 3, d) for d in range(8, 15)) if day.weekday() == 6
    )
    r = await client.post(
        f"{TOURS}/{tour.id}/dates",
        headers=auth_headers(provider),
        json={"date": second_sunday.isoformat(), "start_time": "02:30", "capacity": 5},
    )
    assert (r.status_code, r.json()["error"]["code"]) == (422, "TIME_NOT_IN_ZONE")


async def test_booked_dates_keep_their_time_for_providers(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await _cairo_tour(db_session, provider, status=TourStatus.unpublished)
    booked = await make_tour_date(db_session, tour, days_from_now=10, start_time=time(9))
    free = await make_tour_date(db_session, tour, days_from_now=11, start_time=time(9))
    await make_booking(db_session, await make_user(db_session), tour, booked)
    h = auth_headers(provider)
    r = await client.patch(f"{DATES}/{booked.id}", headers=h, json={"start_time": "11:00"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "DATE_HAS_BOOKINGS")
    r = await client.patch(f"{DATES}/{booked.id}", headers=h, json={"capacity": 20})
    assert r.status_code == 200  # other changes are fine
    for change in ({"time_zone": "Asia/Dubai"}, {"duration_days": 3}):
        r = await client.patch(f"{TOURS}/{tour.id}", headers=h, json=change)
        assert (r.status_code, r.json()["error"]["code"]) == (409, "DATE_HAS_BOOKINGS")
    r = await client.patch(f"{TOURS}/{tour.id}", headers=h, json={"title": "Same times"})
    assert r.status_code == 200

    # Without open bookings, the zone moves every date that hasn't started.
    await db_session.execute(
        Booking.__table__.update()
        .where(Booking.tour_date_id == booked.id)
        .values(status=S.cancelled, cancelled_at=utc_now())
    )
    past = await make_tour_date(db_session, tour, days_from_now=-5, start_time=time(9))
    before = past.starts_at
    r = await client.patch(f"{TOURS}/{tour.id}", headers=h, json={"time_zone": "Asia/Dubai"})
    assert r.status_code == 200, r.text
    listed = {d["id"]: d for d in (await client.get(f"{TOURS}/{tour.id}/dates", headers=h)).json()}
    for item in (booked, free):  # Dubai is UTC+4 all year
        day = listed[str(item.id)]["date"]
        assert listed[str(item.id)]["starts_at"] == f"{day}T05:00:00Z"
        assert listed[str(item.id)]["time_zone"] == "Asia/Dubai"
    assert datetime.fromisoformat(listed[str(past.id)]["starts_at"]) == before  # history


async def test_an_admin_moves_a_booked_date_and_travelers_hear(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    tour = await _cairo_tour(db_session, provider, status=TourStatus.published)
    item = await make_tour_date(db_session, tour, days_from_now=10, start_time=time(9))
    traveler = await make_user(db_session)
    waiting = await make_booking(db_session, traveler, tour, item)
    coming = await make_booking(db_session, traveler, tour, item, status=S.accepted)
    await make_booking(db_session, traveler, tour, item, status=S.cancelled)
    old = item.starts_at
    h = auth_headers(admin)
    listed = (await client.get(f"{ADMIN}/{tour.id}/dates", headers=h)).json()
    assert [d["id"] for d in listed] == [str(item.id)]
    r = await client.patch(
        f"{ADMIN}/{tour.id}/dates/{item.id}", headers=h, json={"start_time": "07:30"}
    )
    assert r.status_code == 200, r.text
    new = datetime.fromisoformat(r.json()["starts_at"])
    assert new == old - timedelta(minutes=90)

    events = (
        await db_session.execute(select(OutboxEvent).where(OutboxEvent.type == "TourTimeChanged"))
    ).scalars()
    payloads = {e.payload["data"]["booking"]["booking_id"]: e.payload["data"] for e in events}
    assert set(payloads) == {str(waiting.id), str(coming.id)}
    for data in payloads.values():
        assert datetime.fromisoformat(data["old_starts_at"]) == old
        assert datetime.fromisoformat(data["new_starts_at"]) == new
        assert data["booking"]["start_time"] == "07:30:00"
        assert data["booking"]["time_zone"] == "Africa/Cairo"
    entry = (
        await db_session.execute(select(AuditEvent).where(AuditEvent.entity_id == item.id))
    ).scalar_one()
    assert (entry.action, entry.actor_id) == ("tour_date.updated", admin.id)
    assert entry.changes is not None and entry.changes["start_time"] == ["09:00", "07:30"]

    # Another tour's id in the path finds nothing; a provider can't use the admin route.
    other = await _cairo_tour(db_session, provider)
    r = await client.patch(
        f"{ADMIN}/{other.id}/dates/{item.id}", headers=h, json={"start_time": "08:00"}
    )
    assert r.status_code == 404
    r = await client.patch(
        f"{ADMIN}/{tour.id}/dates/{item.id}",
        headers=auth_headers(provider),
        json={"start_time": "08:00"},
    )
    assert r.status_code == 403


async def test_a_started_date_keeps_its_time(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    tour = await make_tour(db_session, provider, status=TourStatus.unpublished)
    started = await make_tour_date(db_session, tour, days_from_now=0)  # 00:00 UTC today
    r = await client.patch(
        f"{DATES}/{started.id}", headers=auth_headers(provider), json={"start_time": "23:59"}
    )
    assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_DATE_PASSED")
    r = await client.patch(
        f"{ADMIN}/{tour.id}/dates/{started.id}",
        headers=auth_headers(admin),
        json={"start_time": "23:59"},
    )
    assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_DATE_PASSED")


async def test_a_request_expires_when_its_tour_starts(
    db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    started = await make_tour_date(db_session, tour, days_from_now=0)  # 00:00 UTC today
    later = await make_tour_date(db_session, tour, days_from_now=3)
    traveler = await make_user(db_session)
    fresh_but_started = await make_booking(db_session, traveler, tour, started)
    fresh = await make_booking(db_session, traveler, tour, later)
    old = await make_booking(
        db_session, traveler, tour, later, created_at=utc_now() - timedelta(hours=49)
    )
    sessions = async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    assert set(await close_unanswered(sessions)) == {fresh_but_started.id, old.id}
    for booking, reason in ((fresh_but_started, "date_passed"), (old, "no_answer")):
        await db_session.refresh(booking)
        assert (booking.status, booking.expired_reason) == (S.expired, reason)
    await db_session.refresh(fresh)
    assert fresh.status is S.pending
    events = (
        await db_session.execute(select(OutboxEvent).where(OutboxEvent.type == "BookingExpired"))
    ).scalars()
    reasons = {
        e.payload["data"]["booking"]["booking_id"]: e.payload["data"]["reason"] for e in events
    }
    assert reasons == {str(fresh_but_started.id): "date_passed", str(old.id): "no_answer"}


async def test_a_moved_start_frees_the_travelers_of_that_date(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    admin, traveler = await make_user(db_session, role=UserRole.admin), await make_user(db_session)
    tour = await _cairo_tour(db_session, provider, status=TourStatus.published)
    item = await make_tour_date(db_session, tour, days_from_now=10, start_time=time(9))
    other = await make_tour_date(db_session, tour, days_from_now=11, start_time=time(9))
    waiting = await make_booking(db_session, traveler, tour, item)
    coming = await make_booking(db_session, traveler, tour, item, status=S.accepted)
    gone = await make_booking(db_session, traveler, tour, item, status=S.cancelled)
    elsewhere = await make_booking(db_session, traveler, tour, other, status=S.accepted)

    async def free() -> set[object]:
        stmt = select(Booking.id).where(Booking.free_cancellation)
        return set((await db_session.execute(stmt)).scalars())

    url, h = f"{ADMIN}/{tour.id}/dates/{item.id}", auth_headers(admin)
    assert (await client.patch(url, headers=h, json={"start_time": "09:00"})).status_code == 200
    assert await free() == set()  # nothing moved
    assert (await client.patch(url, headers=h, json={"start_time": "07:30"})).status_code == 200
    assert await free() == {waiting.id, coming.id}
    assert gone.id not in await free() and elsewhere.id not in await free()

    # Whoever books now knows the new time.
    r = await client.post(
        "/api/v1/bookings",
        headers=auth_headers(await make_user(db_session)),
        json={
            "tour_id": str(tour.id),
            "tour_date_id": str(item.id),
            "number_of_travelers": 1,
            "contact_name": "Omar",
            "contact_email": "omar@example.com",
        },
    )
    assert (r.status_code, r.json()["free_cancellation"]) == (201, False)
