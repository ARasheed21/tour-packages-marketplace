from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.pagination import encode_cursor
from app.modules.catalog.models import Category, Destination
from app.modules.tours.models import Tour, TourDate, TourDateStatus, TourStatus
from app.modules.users.models import ApprovalStatus, User
from tests.factories import make_provider, make_tour, make_tour_date

URL = "/api/v1/tours"
LIVE = TourStatus.published


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session, business_name="Nile Tours")


async def _ids(client: AsyncClient, **params: Any) -> list[str]:
    r = await client.get(URL, params=params)
    assert r.status_code == 200, r.text
    return [t["id"] for t in r.json()["items"]]


async def test_only_published_tours_of_approved_providers(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    live = await make_tour(db_session, provider, status=LIVE)
    unseen = [await make_tour(db_session, provider, status=s) for s in TourStatus if s is not LIVE]
    blocked = await make_provider(db_session, approval_status=ApprovalStatus.suspended)
    unseen.append(await make_tour(db_session, blocked, status=LIVE))
    assert await _ids(client) == [str(live.id)]
    for tour in unseen:
        assert (await client.get(f"{URL}/{tour.id}")).status_code == 404
        assert (await client.get(f"{URL}/{tour.id}/dates")).status_code == 404
    assert (await client.get(f"{URL}/{uuid7()}")).status_code == 404


async def test_list_item_shape(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider, status=LIVE)
    body = (await client.get(URL)).json()
    assert body["page"] == {"limit": 20, "next_cursor": None, "prev_cursor": None}
    item = body["items"][0]
    assert item["title"] == "Luxor Day Tour"
    assert item["price_per_person"] == "50.00"
    assert item["provider"] == {"id": str(tour.provider_id), "business_name": "Nile Tours"}
    assert item["destination"]["country_code"] == "EG"
    assert item["cover_image"]["url"].startswith("http://test/media/")
    assert "status" not in item


async def test_detail_never_exposes_provider_contact(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    assert provider.provider_profile is not None
    provider.provider_profile.contact_email = "private@example.com"
    provider.provider_profile.phone = "+201234567"
    tour = await make_tour(db_session, provider, status=LIVE, included_items=["Lunch"])
    r = await client.get(f"{URL}/{tour.id}")
    assert r.status_code == 200
    body = r.json()
    assert body["included_items"] == ["Lunch"]
    assert body["meeting_point"] == "Luxor Temple gate"
    assert len(body["images"]) == 1
    assert body["provider"]["business_name"] == "Nile Tours"
    for secret in ("private@example.com", "+201234567", provider.email, "rejection_reason"):
        assert secret not in r.text


async def test_keyword_search(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    dubai = Destination(name="Dubai Marina", slug="dubai-marina", country_code="AE")
    db_session.add(dubai)
    await db_session.flush()
    by_title = await make_tour(db_session, provider, status=LIVE, title="Desert 100% Safari_X")
    by_place = await make_tour(
        db_session, provider, status=LIVE, title="City walk", destination=dubai
    )
    assert await _ids(client, q="SAFARI") == [str(by_title.id)]
    assert await _ids(client, q="  dubai ") == [str(by_place.id)]
    assert await _ids(client, q="100%") == [str(by_title.id)]
    assert await _ids(client, q="safari_x") == [str(by_title.id)]
    assert await _ids(client, q="%") == [str(by_title.id)]
    assert await _ids(client, q="C_ty") == []
    assert len(await _ids(client, q="   ")) == 2
    for bad in ("a\x00b", "x" * 101):
        assert (await client.get(URL, params={"q": bad})).status_code == 422


async def test_filters(client: AsyncClient, db_session: AsyncSession, provider: User) -> None:
    diving = Category(name="Diving", slug="diving")
    hurghada = Destination(name="Hurghada", slug="hurghada", country_code="EG")
    db_session.add_all([diving, hurghada])
    await db_session.flush()
    a = await make_tour(
        db_session,
        provider,
        status=LIVE,
        category=diving,
        destination=hurghada,
        price_per_person=Decimal("80"),
        duration_days=3,
        average_rating=Decimal("4.5"),
        is_featured=True,
    )
    b = await make_tour(db_session, provider, status=LIVE, price_per_person=Decimal("20"))
    only_a: list[dict[str, Any]] = [
        {"category": "diving"},
        {"destination": "hurghada"},
        {"min_price": "80"},
        {"min_duration": 2},
        {"min_rating": 4.5},
        {"featured": "true"},
        {"category": "diving", "destination": "hurghada", "max_price": 80},
    ]
    only_b: list[dict[str, Any]] = [
        {"max_price": "79.99"},
        {"max_duration": 2},
        {"featured": "false"},
    ]
    for params in only_a:
        assert await _ids(client, **params) == [str(a.id)], params
    for params in only_b:
        assert await _ids(client, **params) == [str(b.id)], params
    assert await _ids(client, category="no-such") == []
    for bad in (
        {"min_price": -1},
        {"min_price": "NaN"},
        {"max_price": "1e400"},
        {"min_rating": 6},
        {"min_duration": 10**12},
        {"sort": "secret"},
        {"limit": 101},
    ):
        assert (await client.get(URL, params=bad)).status_code == 422, bad


async def test_odd_but_valid_numbers(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider, status=LIVE)
    for zero in ("0e-99999", "0." + "0" * 20_000):
        for field in ("min_price", "min_rating"):
            assert await _ids(client, **{field: zero}) == [str(tour.id)]
        assert await _ids(client, max_price=zero) == []
        cursor = encode_cursor({"s": "price_asc", "v": zero, "id": str(uuid7())})
        if len(cursor) <= 512:
            assert await _ids(client, sort="price_asc", cursor=cursor) == [str(tour.id)]


async def _spread(session: AsyncSession, provider: User) -> list[Tour]:
    """Twelve tours where every sort column has many ties."""
    base = datetime(2026, 1, 1, 12, 30, 15, 123456, tzinfo=UTC)
    category = Category(name="C", slug="c")
    destination = Destination(name="D", slug="d", country_code="EG")
    session.add_all([category, destination])
    await session.flush()
    return [
        await make_tour(
            session,
            provider,
            status=LIVE,
            category=category,
            destination=destination,
            published_at=base + timedelta(days=i % 3),
            price_per_person=Decimal(10 + i % 4),
            average_rating=Decimal(i % 2) + Decimal("3.25"),
            booking_count=i % 3,
        )
        for i in range(12)
    ]


@pytest.mark.parametrize(
    ("sort", "column", "descending"),
    [
        ("newest", "published_at", True),
        ("price_asc", "price_per_person", False),
        ("price_desc", "price_per_person", True),
        ("rating", "average_rating", True),
        ("popularity", "booking_count", True),
    ],
)
async def test_every_sort_pages_through_ties(
    client: AsyncClient,
    db_session: AsyncSession,
    provider: User,
    sort: str,
    column: str,
    descending: bool,
) -> None:
    tours = await _spread(db_session, provider)
    expected = [
        str(t.id)
        for t in sorted(tours, key=lambda t: (getattr(t, column), t.id), reverse=descending)
    ]
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(10):
        params: dict[str, Any] = {"sort": sort, "limit": 5}
        if cursor:
            params["cursor"] = cursor
        body = (await client.get(URL, params=params)).json()
        seen += [t["id"] for t in body["items"]]
        cursor = body["page"]["next_cursor"]
        if cursor is None:
            break
    assert seen == expected


@pytest.mark.parametrize(
    ("sort", "values"),
    [
        ("price_asc", {"s": "newest", "v": "2026-01-01T00:00:00+00:00"}),
        ("price_asc", {"s": "price_asc", "v": "NaN"}),
        ("price_asc", {"s": "price_asc", "v": "Infinity"}),
        ("price_asc", {"s": "price_asc", "v": "1e999999"}),
        ("price_asc", {"s": "price_asc", "v": "1e-20000"}),
        ("price_asc", {"s": "price_asc", "v": [0, [1], -20000]}),
        ("price_asc", {"s": "price_asc", "v": None}),
        ("price_asc", {"s": "price_asc"}),
        ("popularity", {"s": "popularity", "v": 10**30}),
        ("popularity", {"s": "popularity", "v": "x"}),
        ("popularity", {"s": "popularity", "v": [1]}),
        ("newest", {"s": "newest", "v": "yesterday"}),
        ("newest", {"s": "newest", "v": "2026-01-01T00:00:00"}),
        ("newest", {"s": "newest", "v": "0001-01-01T00:00:00+23:00"}),
        ("newest", {"s": "newest", "v": 5}),
    ],
)
async def test_tampered_cursors(client: AsyncClient, sort: str, values: dict[str, Any]) -> None:
    cursor = encode_cursor({"id": str(uuid7()), **values})
    r = await client.get(URL, params={"sort": sort, "cursor": cursor})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "INVALID_CURSOR"


async def test_cursor_with_bad_id_or_garbage(client: AsyncClient) -> None:
    bad_id = encode_cursor({"s": "popularity", "v": 1, "id": "nope"})
    for cursor in (bad_id, "%%%garbage"):
        r = await client.get(URL, params={"sort": "popularity", "cursor": cursor})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "INVALID_CURSOR"


async def test_public_dates(client: AsyncClient, db_session: AsyncSession, provider: User) -> None:
    tour = await make_tour(db_session, provider, status=LIVE)
    later = await make_tour_date(db_session, tour, days_from_now=9, capacity=10, reserved=10)
    soon = await make_tour_date(db_session, tour, days_from_now=1, capacity=10, reserved=3)
    await make_tour_date(db_session, tour, days_from_now=0)  # started at 00:00 UTC today
    await make_tour_date(db_session, tour, days_from_now=-1)
    await make_tour_date(db_session, tour, days_from_now=4, status=TourDateStatus.closed)
    r = await client.get(f"{URL}/{tour.id}/dates")
    body = r.json()
    deadlines = [datetime.fromisoformat(item.pop("cancellation_deadline")) for item in body]

    def listed(item: TourDate, places: int) -> dict[str, object]:
        day = item.date.isoformat()
        end = (item.date + timedelta(days=1)).isoformat()
        return {
            "id": str(item.id),
            "date": day,
            "start_time": "00:00",
            "starts_at": f"{day}T00:00:00Z",
            "ends_at": f"{end}T00:00:00Z",
            "time_zone": "UTC",
            "available_capacity": places,
        }

    assert body == [listed(soon, 7), listed(later, 0)]
    # 24 hours before the date starts, unless an admin changes the setting.
    starts = [datetime(d.year, d.month, d.day, tzinfo=UTC) for d in (soon.date, later.date)]
    assert deadlines == [start - timedelta(hours=24) for start in starts]
