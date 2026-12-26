from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.clock import utc_today
from app.core.pagination import encode_cursor
from app.modules.catalog.models import Category, Destination
from app.modules.tours.models import Tour, TourDate, TourDateStatus, TourFeature, TourStatus
from app.modules.users.models import ApprovalStatus, User
from app.tour_features import FEATURES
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
    assert (item["price_per_person"], item["from_price"]) == ("50.00", "50.00")
    assert item["prices_differ"] is False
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
        {"month": "2027-13"},
        {"month": "2027-3"},
        {"month": "2027-03\n"},
        {"month": "20\u0662\u0667-03"},
        {"month": ""},
    ):
        assert (await client.get(URL, params=bad)).status_code == 422, bad


async def test_month_finds_tours_that_can_be_booked_then(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    async def tour_on(day: date, **fields: Any) -> str:
        tour = await make_tour(db_session, provider, status=LIVE)
        days = (day - utc_today()).days
        await make_tour_date(db_session, tour, days_from_now=days, **fields)
        return str(tour.id)

    year = utc_today().year + 1
    first = await tour_on(date(year, 12, 1))
    last = await tour_on(date(year, 12, 31))
    after = await tour_on(date(year + 1, 1, 1))
    await tour_on(date(year, 11, 30))
    await tour_on(date(year, 12, 5), capacity=4, reserved=4)
    await tour_on(date(year, 12, 5), status=TourDateStatus.closed)
    await make_tour(db_session, provider, status=LIVE)

    assert set(await _ids(client, month=f"{year}-12")) == {first, last}
    assert await _ids(client, month=f"{year + 1}-01") == [after]
    assert await _ids(client, month=f"{year + 1}-02") == []
    assert await _ids(client, month=f"{year}-12", max_price=1) == []


async def test_month_and_price_have_to_fit_the_same_date(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    year = utc_today().year + 1
    tour = await make_tour(
        db_session,
        provider,
        status=LIVE,
        price_per_person=Decimal("90"),
        from_price=Decimal("40"),
    )
    for month, price in ((1, Decimal("40")), (3, None)):
        days = (date(year, month, 10) - utc_today()).days
        await make_tour_date(db_session, tour, days_from_now=days, price_per_person=price)
    january, march = f"{year}-01", f"{year}-03"
    assert await _ids(client, month=january, max_price=50) == [str(tour.id)]
    assert await _ids(client, month=march, max_price=50) == []
    assert await _ids(client, month=march, min_price=50) == [str(tour.id)]
    assert await _ids(client, month=january, min_price=50) == []
    assert await _ids(client, max_price=50) == [str(tour.id)]


async def test_month_leaves_out_dates_that_have_started(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider, status=LIVE)
    started = await make_tour_date(db_session, tour, days_from_now=0)  # at 00:00 UTC today
    assert await _ids(client, month=f"{started.date:%Y-%m}") == []


async def test_month_is_the_one_where_the_tour_happens(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    """The first of the month in Auckland still starts in the month before by UTC."""
    tour = await make_tour(db_session, provider, status=LIVE, time_zone="Pacific/Auckland")
    year = utc_today().year + 1
    days = (date(year, 6, 1) - utc_today()).days
    item = await make_tour_date(db_session, tour, days_from_now=days, start_time=time(9))
    assert item.starts_at.month == 5
    assert await _ids(client, month=f"{year}-06") == [str(tour.id)]
    assert await _ids(client, month=f"{year}-05") == []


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
            "price_per_person": "50.00",
        }

    assert body == [listed(soon, 7), listed(later, 0)]


# --- the "from" price ----------------------------------------------------------------


async def test_price_sort_and_filters_use_the_from_price(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    a = await make_tour(db_session, provider, status=LIVE, from_price=Decimal("90.00"))
    b = await make_tour(
        db_session,
        provider,
        status=LIVE,
        price_per_person=Decimal("80.00"),
        from_price=Decimal("80.00"),
    )
    assert await _ids(client, sort="price_asc") == [str(b.id), str(a.id)]
    assert await _ids(client, sort="price_desc") == [str(a.id), str(b.id)]
    assert await _ids(client, max_price=85) == [str(b.id)]
    assert await _ids(client, min_price=85) == [str(a.id)]
    item = (await client.get(f"{URL}/{a.id}")).json()
    assert (item["price_per_person"], item["from_price"]) == ("50.00", "90.00")


@pytest.mark.parametrize("sort", ["price_asc", "price_desc"])
async def test_paging_by_price_shows_every_tour_once(
    client: AsyncClient, db_session: AsyncSession, provider: User, sort: str
) -> None:
    # The own price goes the other way, and one tour has no "from" price yet: its own 65 counts.
    prices = [("90", "60.00"), ("80", "70.00"), ("70", "70.00"), ("60", "80.00"), ("65.00", None)]
    tours = [
        await make_tour(
            db_session,
            provider,
            status=LIVE,
            price_per_person=Decimal(own),
            from_price=Decimal(low) if low else None,
        )
        for own, low in prices
    ]
    seen: list[tuple[str, str]] = []
    cursor: str | None = None
    for _ in range(4):
        params: dict[str, Any] = {"sort": sort, "limit": 2} | ({"cursor": cursor} if cursor else {})
        body = (await client.get(URL, params=params)).json()
        seen += [(t["from_price"], t["id"]) for t in body["items"]]
        cursor = body["page"]["next_cursor"]
        if cursor is None:
            break
    assert [price for price, _ in seen] == sorted(
        ("60.00", "65.00", "70.00", "70.00", "80.00"), reverse=sort == "price_desc"
    )
    assert sorted(i for _, i in seen) == sorted(str(t.id) for t in tours)


async def test_public_dates_carry_their_price(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider, status=LIVE)
    await make_tour_date(db_session, tour, days_from_now=1, price_per_person=Decimal(80))
    await make_tour_date(db_session, tour, days_from_now=2)
    body = (await client.get(f"{URL}/{tour.id}/dates")).json()
    assert [d["price_per_person"] for d in body] == ["80.00", "50.00"]


async def test_the_list_says_whose_dates_have_different_prices(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    """Only dates that can be booked count, like for the "from" price."""
    differ, same, sold_out = [await make_tour(db_session, provider, status=LIVE) for _ in range(3)]
    for tour, own, reserved in ((differ, 80, 0), (same, 50, 0), (sold_out, 80, 10)):
        await make_tour_date(db_session, tour, days_from_now=3)
        await make_tour_date(
            db_session, tour, days_from_now=4, price_per_person=Decimal(own), reserved=reserved
        )
    items = (await client.get(URL)).json()["items"]
    assert {t["id"]: t["prices_differ"] for t in items} == {
        str(differ.id): True,
        str(same.id): False,
        str(sold_out.id): False,
    }


async def test_a_lowest_price_that_just_sold_out_still_says_from(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    """Until the scheduled run, the list has a price that no date has any more. Without "From" it
    would look like the price of every date."""
    tour = await make_tour(db_session, provider, status=LIVE)
    await make_tour_date(db_session, tour, days_from_now=3, reserved=10)
    await make_tour_date(db_session, tour, days_from_now=4, price_per_person=Decimal(80))
    [item] = (await client.get(URL)).json()["items"]
    assert (item["from_price"], item["prices_differ"]) == ("50.00", True)


# --- features ------------------------------------------------------------------------


async def _with_features(
    session: AsyncSession, provider: User, features: dict[str, bool], **fields: Any
) -> Tour:
    tour = await make_tour(session, provider, status=LIVE, **fields)
    session.add_all(TourFeature(tour_id=tour.id, feature=k, offered=v) for k, v in features.items())
    await session.flush()
    return tour


async def test_the_list_of_features(client: AsyncClient) -> None:
    r = await client.get("/api/v1/tour-features")
    assert r.status_code == 200
    assert r.json() == [{"key": f.key, "label": f.label, "group": f.group} for f in FEATURES]
    assert "public" in r.headers["Cache-Control"]


async def test_the_page_shows_only_confirmed_features(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    given = {"private_tour": True, "hotel_pickup": True, "pets_allowed": False, "retired": True}
    tour = await _with_features(db_session, provider, given)
    r = await client.get(f"{URL}/{tour.id}")
    assert r.json()["features"] == ["hotel_pickup", "private_tour"]
    assert "pets_allowed" not in r.text
    other = await make_tour(db_session, provider, status=LIVE)
    assert (await client.get(f"{URL}/{other.id}")).json()["features"] == []


async def test_the_list_says_nothing_about_features(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    await _with_features(db_session, provider, {"hotel_pickup": True, "pets_allowed": False})
    r = await client.get(URL)
    assert len(r.json()["items"]) == 1
    assert "features" not in r.json()["items"][0] and "pets_allowed" not in r.text


async def test_a_feature_filter_needs_every_yes(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    both = await _with_features(
        db_session, provider, {"hotel_pickup": True, "family_friendly": True}
    )
    one = await _with_features(
        db_session, provider, {"hotel_pickup": True, "family_friendly": False}
    )
    await make_tour(db_session, provider, status=LIVE)
    assert set(await _ids(client, features="hotel_pickup")) == {str(both.id), str(one.id)}
    assert await _ids(client, features=["hotel_pickup", "family_friendly"]) == [str(both.id)]
    assert await _ids(client, features=["family_friendly"] * 15) == [str(both.id)]
    assert await _ids(client, features=[f.key for f in FEATURES]) == []


async def test_features_combine_with_the_other_filters(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    yes = {"hotel_pickup": True}
    cheap = await _with_features(db_session, provider, yes, price_per_person=Decimal(20))
    dear = await _with_features(db_session, provider, yes, price_per_person=Decimal(90))
    plain = await make_tour(db_session, provider, status=LIVE, price_per_person=Decimal(20))
    for tour in (cheap, dear, plain):
        await make_tour_date(db_session, tour, days_from_now=40)
    month = (utc_today() + timedelta(days=40)).strftime("%Y-%m")
    wanted = {"features": "hotel_pickup", "max_price": 50}
    assert await _ids(client, **wanted) == [str(cheap.id)]
    assert await _ids(client, **wanted, month=month) == [str(cheap.id)]
    assert await _ids(client, **wanted, month="2099-01") == []


@pytest.mark.parametrize("sort", ["newest", "price_asc"])
async def test_paging_with_a_feature_filter(
    client: AsyncClient, db_session: AsyncSession, provider: User, sort: str
) -> None:
    wanted = set()
    for i in range(10):
        tour = await _with_features(db_session, provider, {"hotel_pickup": i % 2 == 0})
        if i % 2 == 0:
            wanted.add(str(tour.id))
    seen: list[str] = []
    cursor: dict[str, str] = {}
    while True:
        params = {"features": "hotel_pickup", "limit": 2, "sort": sort} | cursor
        body = (await client.get(URL, params=params)).json()
        seen += [t["id"] for t in body["items"]]
        if body["page"]["next_cursor"] is None:
            break
        cursor = {"cursor": body["page"]["next_cursor"]}
    assert len(seen) == 5 and set(seen) == wanted


@pytest.mark.parametrize("bad", ["unknown", "", "hotel_pickup,pets_allowed", "HOTEL_PICKUP"])
async def test_an_unknown_feature_is_refused(client: AsyncClient, bad: str) -> None:
    r = await client.get(URL, params={"features": ["hotel_pickup", bad]})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")


async def test_too_many_features_are_refused(client: AsyncClient) -> None:
    r = await client.get(URL, params={"features": ["hotel_pickup"] * (len(FEATURES) + 1)})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")
