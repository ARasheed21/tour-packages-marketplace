from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.clock import utc_today
from app.modules.tours.models import TourStatus
from app.modules.tours.repository import TourRepository
from app.modules.users.models import User
from tests.factories import make_provider, make_tour, make_tour_date
from tests.helpers import auth_headers

TOURS = "/api/v1/provider/tours"
DATES = "/api/v1/provider/tour-dates"


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


def _day(offset: int) -> str:
    return (utc_today() + timedelta(days=offset)).isoformat()


async def test_add_and_list_dates(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider)
    h = auth_headers(provider)
    for offset in (9, 1):
        r = await client.post(
            f"{TOURS}/{tour.id}/dates", headers=h, json={"date": _day(offset), "capacity": 12}
        )
        assert r.status_code == 201, r.text
    body = r.json()
    assert body["date"] == _day(1)
    assert (body["capacity"], body["reserved_capacity"], body["available_capacity"]) == (12, 0, 12)
    assert body["status"] == "open"
    # No start time and none on the tour: 09:00 in the tour's zone (UTC here).
    assert (body["start_time"], body["time_zone"]) == ("09:00", "UTC")
    assert body["starts_at"] == f"{_day(1)}T09:00:00Z"
    assert body["ends_at"] == f"{_day(2)}T00:00:00Z"
    await make_tour_date(db_session, tour, days_from_now=-3)  # the provider still sees past dates
    listed = (await client.get(f"{TOURS}/{tour.id}/dates", headers=h)).json()
    assert [d["date"] for d in listed] == [_day(-3), _day(1), _day(9)]


async def test_past_date_is_rejected(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider)
    r = await client.post(
        f"{TOURS}/{tour.id}/dates",
        headers=auth_headers(provider),
        json={"date": _day(-1), "capacity": 5},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "DATE_IN_PAST"


@pytest.mark.parametrize(
    "body",
    [
        {"date": "2099-01-01", "capacity": 0},
        {"date": "2099-01-01", "capacity": 10**10},
        {"date": "not-a-date", "capacity": 5},
        {"date": "2099-01-01", "capacity": 5, "reserved_capacity": 1},
    ],
)
async def test_invalid_bodies(
    client: AsyncClient, db_session: AsyncSession, provider: User, body: dict[str, Any]
) -> None:
    tour = await make_tour(db_session, provider)
    r = await client.post(f"{TOURS}/{tour.id}/dates", headers=auth_headers(provider), json=body)
    assert r.status_code == 422


@pytest.mark.parametrize("lose_race", [False, True])
async def test_duplicate_date_is_conflict(
    client: AsyncClient,
    db_session: AsyncSession,
    provider: User,
    monkeypatch: pytest.MonkeyPatch,
    lose_race: bool,
) -> None:
    if lose_race:

        async def never(*_: object) -> bool:
            return False

        monkeypatch.setattr(TourRepository, "date_exists", never)
    tour = await make_tour(db_session, provider)
    url, h = f"{TOURS}/{tour.id}/dates", auth_headers(provider)
    body = {"date": _day(5), "capacity": 5}
    assert (await client.post(url, headers=h, json=body)).status_code == 201
    r = await client.post(url, headers=h, json=body)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "TOUR_DATE_EXISTS"


async def test_capacity_cannot_go_below_reserved(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(
        db_session, provider, status=TourStatus.published, published_at=datetime.now(UTC)
    )
    item = await make_tour_date(db_session, tour, capacity=10, reserved=4)
    h = auth_headers(provider)
    r = await client.patch(f"{DATES}/{item.id}", headers=h, json={"capacity": 3})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "CAPACITY_BELOW_RESERVED"
    assert r.json()["error"]["details"] == {"requested": 3, "reserved": 4}
    ok = await client.patch(f"{DATES}/{item.id}", headers=h, json={"capacity": 4})
    assert ok.status_code == 200
    assert ok.json()["available_capacity"] == 0


async def test_close_and_reopen(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    item = await make_tour_date(db_session, await make_tour(db_session, provider))
    h = auth_headers(provider)
    for status in ("closed", "open"):
        r = await client.patch(f"{DATES}/{item.id}", headers=h, json={"status": status})
        assert r.json()["status"] == status
    assert (
        await client.patch(f"{DATES}/{item.id}", headers=h, json={"capacity": None})
    ).status_code == 422


@pytest.mark.parametrize("status", list(TourStatus))
async def test_which_states_allow_date_changes(
    client: AsyncClient, db_session: AsyncSession, provider: User, status: TourStatus
) -> None:
    tour = await make_tour(db_session, provider, status=status)
    item = await make_tour_date(db_session, tour)
    h = auth_headers(provider)
    blocked = status in (TourStatus.hidden, TourStatus.archived)
    add = await client.post(
        f"{TOURS}/{tour.id}/dates", headers=h, json={"date": _day(20), "capacity": 5}
    )
    edit = await client.patch(f"{DATES}/{item.id}", headers=h, json={"capacity": 8})
    assert (add.status_code, edit.status_code) == ((409, 409) if blocked else (201, 200))


async def test_foreign_or_unknown_dates_are_404(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    foreign_tour = await make_tour(db_session, await make_provider(db_session))
    foreign = await make_tour_date(db_session, foreign_tour)
    h = auth_headers(provider)
    for date_id in (foreign.id, uuid7()):
        r = await client.patch(f"{DATES}/{date_id}", headers=h, json={"capacity": 8})
        assert r.status_code == 404
    url = f"{TOURS}/{foreign_tour.id}/dates"
    assert (await client.get(url, headers=h)).status_code == 404
    body = {"date": _day(3), "capacity": 5}
    assert (await client.post(url, headers=h, json=body)).status_code == 404
