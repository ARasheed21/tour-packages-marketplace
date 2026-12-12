import asyncio
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.audit.models import AuditEvent
from app.modules.bookings import workflow
from app.modules.bookings.models import BookingStatus
from app.modules.bookings.states import cancellation_deadline
from app.modules.settings.schemas import PlatformSettingsUpdate
from app.modules.settings.service import update_settings
from app.modules.tours.models import TourStatus
from app.modules.users.models import User, UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers, image_bytes

URL = "/api/v1/admin/settings"
DEFAULTS = {
    "cancellation_cutoff_hours": 24,
    "pending_booking_expiry_hours": 48,
    "max_open_requests_per_traveler": 10,
    "max_images_per_tour": 10,
    "show_provider_contact_to_travelers": False,
}


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


async def _set(client: AsyncClient, admin: User, **values: Any) -> None:
    r = await client.patch(URL, headers=auth_headers(admin), json=values)
    assert r.status_code == 200, r.text


async def test_defaults_then_changes(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    h = auth_headers(admin)
    r = await client.get(URL, headers=h)
    assert (r.status_code, r.json()) == (200, DEFAULTS)

    r = await client.patch(URL, headers=h, json={"cancellation_cutoff_hours": 48})
    assert (r.status_code, r.json()) == (200, DEFAULTS | {"cancellation_cutoff_hours": 48})
    r = await client.patch(URL, headers=h, json={"max_images_per_tour": 3})
    expected = DEFAULTS | {"cancellation_cutoff_hours": 48, "max_images_per_tour": 3}
    assert r.json() == expected
    await _set(client, admin, max_images_per_tour=3)  # nothing changes, so nothing is audited
    await _set(client, admin)
    assert (await client.get(URL, headers=h)).json() == expected

    stmt = select(AuditEvent).where(AuditEvent.action == "settings.updated").order_by(AuditEvent.id)
    events = list((await db_session.execute(stmt)).scalars())
    assert [e.metadata_ for e in events] == [
        {"changes": {"cancellation_cutoff_hours": [24, 48]}},
        {"changes": {"max_images_per_tour": [10, 3]}},
    ]
    assert events[0].actor_id == admin.id


@pytest.mark.parametrize(
    "body",
    [
        {"cancellation_cutoff_hours": -1},
        {"cancellation_cutoff_hours": 721},
        {"cancellation_cutoff_hours": None},
        {"cancellation_cutoff_hours": True},
        {"cancellation_cutoff_hours": "24"},
        {"pending_booking_expiry_hours": 0},
        {"max_open_requests_per_traveler": 0},
        {"max_images_per_tour": 0},
        {"max_images_per_tour": 31},
        {"show_provider_contact_to_travelers": 1},
        {"unknown": 1},
    ],
)
async def test_invalid_values(client: AsyncClient, admin: User, body: dict[str, Any]) -> None:
    r = await client.patch(URL, headers=auth_headers(admin), json=body)
    assert r.status_code == 422
    assert (await client.get(URL, headers=auth_headers(admin))).json() == DEFAULTS


async def test_cancellation_cutoff(
    client: AsyncClient, db_session: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    traveler, provider = await make_user(db_session), await make_provider(db_session)
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    date = await make_tour_date(db_session, tour, days_from_now=9)
    booking = await make_booking(db_session, traveler, tour, date, status=BookingStatus.accepted)
    midnight = cancellation_deadline(date.date, 0)
    monkeypatch.setattr(workflow, "utc_now", lambda: midnight - timedelta(hours=36))
    url = f"/api/v1/bookings/{booking.id}/cancel"

    await _set(client, admin, cancellation_cutoff_hours=48)
    r = await client.post(url, headers=auth_headers(traveler))
    assert r.json()["error"]["code"] == "CANCELLATION_WINDOW_CLOSED"
    assert "48 hours" in r.json()["error"]["message"]
    deadline = (midnight - timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert r.json()["error"]["details"] == {"deadline": deadline}

    await _set(client, admin, cancellation_cutoff_hours=24)
    r = await client.post(url, headers=auth_headers(traveler))
    assert r.status_code == 200


async def test_image_limit(client: AsyncClient, db_session: AsyncSession, admin: User) -> None:
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider, with_image=False)
    await _set(client, admin, max_images_per_tour=1)
    codes = []
    for _ in range(2):
        r = await client.post(
            f"/api/v1/provider/tours/{tour.id}/images",
            headers=auth_headers(provider),
            files={"file": ("a.jpg", image_bytes(), "image/jpeg")},
        )
        codes.append(r.status_code)
    assert codes == [201, 409]
    assert "at most 1 image" in r.json()["error"]["message"]


async def test_provider_contact_follows_the_setting(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    traveler, provider = await make_user(db_session), await make_provider(db_session)
    assert provider.provider_profile is not None
    provider.provider_profile.contact_email = "desk@nile.example"
    provider.provider_profile.phone = "+20123456"
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    h = auth_headers(traveler)
    for enabled in (False, True):
        await _set(client, admin, show_provider_contact_to_travelers=enabled)
        for offset, status in enumerate(BookingStatus):
            date = await make_tour_date(db_session, tour, days_from_now=5 + offset + 10 * enabled)
            booking = await make_booking(db_session, traveler, tour, date, status=status)
            one = (await client.get(f"/api/v1/bookings/{booking.id}", headers=h)).json()
            first = (await client.get("/api/v1/me/bookings", headers=h)).json()["items"][0]
            shown = enabled and status in (BookingStatus.accepted, BookingStatus.completed)
            for body in (one, first):
                contact = (body["provider"]["contact_email"], body["provider"]["phone"])
                assert contact == (("desk@nile.example", "+20123456") if shown else (None, None))
    public = await client.get(f"/api/v1/tours/{tour.id}")
    assert "desk@nile.example" not in public.text and "+20123456" not in public.text


async def test_simultaneous_changes_are_audited_one_after_the_other(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        await s.commit()

    async def change(images: int) -> None:
        async with sessions() as s:
            await update_settings(
                s, PlatformSettingsUpdate(max_images_per_tour=images), admin, None
            )

    await asyncio.gather(*(change(n) for n in range(1, 7)))
    async with sessions() as s:
        events = (await s.execute(select(AuditEvent.metadata_))).scalars()
        changes = [e["changes"]["max_images_per_tour"] for e in events]
    # Each change starts where another one ended, so no old value appears twice.
    assert len({old for old, _ in changes}) == 6
