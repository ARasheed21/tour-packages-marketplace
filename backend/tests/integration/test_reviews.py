from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.clock import utc_now, utc_today
from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.payments.models import Payment
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import User, UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

ADMIN = "/api/v1/admin/reviews"


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(
        db_session, name="Mona Adel Hassan", email="mona-login@example.com", google=True
    )


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


@pytest.fixture
async def tour(db_session: AsyncSession) -> Tour:
    tour = await make_tour(db_session, await make_provider(db_session), status=TourStatus.published)
    await db_session.refresh(tour)  # read the rating back as the database stores it
    return tour


async def _booking(
    session: AsyncSession,
    traveler: User,
    tour: Tour,
    status: BookingStatus = BookingStatus.completed,
) -> Booking:
    _booking.day -= 1  # type: ignore[attr-defined]
    date = await make_tour_date(session, tour, days_from_now=_booking.day)  # type: ignore[attr-defined]
    return await make_booking(session, traveler, tour, date, status=status)


_booking.day = 0  # type: ignore[attr-defined]


async def _send(client: AsyncClient, user: User, booking: Booking, **body: Any) -> Response:
    return await client.post(
        f"/api/v1/bookings/{booking.id}/reviews", headers=auth_headers(user), json=body
    )


async def _rating(client: AsyncClient, tour: Tour) -> tuple[str, int]:
    body = (await client.get(f"/api/v1/tours/{tour.id}")).json()
    return body["average_rating"], body["review_count"]


async def test_reviews_make_up_the_rating(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour
) -> None:
    assert await _rating(client, tour) == ("0.00", 0)
    first = await _booking(db_session, traveler, tour)
    r = await _send(client, traveler, first, rating=5, comment="  Wonderful guide ")
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["rating"], body["comment"], body["status"]) == (5, "Wonderful guide", "visible")
    assert (body["booking_id"], body["tour_id"]) == (str(first.id), str(tour.id))

    # Another trip on the same tour is no second voice.
    again = await _booking(db_session, traveler, tour)
    r = await _send(client, traveler, again, rating=5)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "REVIEW_ALREADY_EXISTS")

    other = await make_user(db_session, google=True)
    r = await _send(client, other, await _booking(db_session, other, tour), rating=4)
    assert (r.status_code, r.json()["comment"]) == (201, None)
    assert await _rating(client, tour) == ("4.50", 2)

    mine = await client.get(f"/api/v1/bookings/{first.id}", headers=auth_headers(traveler))
    assert mine.json()["review"] == body
    listed = await client.get("/api/v1/me/bookings", headers=auth_headers(traveler))
    assert [b["review"] for b in listed.json()["items"]] == [None, body]


@pytest.mark.parametrize(
    ("mode", "paid", "counts"),
    [(None, False, False), ("live", True, True), ("live", False, False), ("test", True, False)],
)
async def test_only_confirmed_travelers_make_up_the_rating(
    client: AsyncClient,
    db_session: AsyncSession,
    admin: User,
    tour: Tour,
    mode: str | None,
    paid: bool,
    counts: bool,
) -> None:
    """A password account proves nothing, and neither does a payment without real money."""
    someone = await make_user(db_session)
    booking = await _booking(db_session, someone, tour)
    if mode is not None:
        db_session.add(
            Payment(
                reference_type="booking",
                reference_id=booking.id,
                payer_id=someone.id,
                payee_id=tour.provider_id,
                mode=mode,
                price_minor=10_000,
                price_currency="USD",
                rate=Decimal(50),
                rate_day=utc_today(),
                amount_minor=500_000,
                currency="EGP",
                commission_percent=10,
                state="paid" if paid else "unpaid",
                paid_at=utc_now() if paid else None,
            )
        )
        await db_session.flush()
    assert (await _send(client, someone, booking, rating=5)).status_code == 201
    await db_session.refresh(tour)
    assert await _rating(client, tour) == (("5.00", 1) if counts else ("0.00", 0))
    # Everybody can read it all the same.
    [public] = (await client.get(f"/api/v1/tours/{tour.id}/reviews")).json()["items"]
    [listed] = (await client.get(ADMIN, headers=auth_headers(admin))).json()["items"]
    assert public["confirmed"] is listed["confirmed"] is counts


async def test_only_one_review_per_booking(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    assert (await _send(client, traveler, booking, rating=5)).status_code == 201
    r = await _send(client, traveler, booking, rating=1)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "REVIEW_ALREADY_EXISTS")
    assert await _rating(client, tour) == ("5.00", 1)


async def test_who_can_review(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour
) -> None:
    for status in set(BookingStatus) - {BookingStatus.completed}:
        booking = await _booking(db_session, traveler, tour, status)
        r = await _send(client, traveler, booking, rating=5)
        assert (r.status_code, r.json()["error"]["code"]) == (409, "REVIEW_NOT_ALLOWED"), status
        mine = await client.get(f"/api/v1/bookings/{booking.id}", headers=auth_headers(traveler))
        assert mine.json()["review"] is None
    done = await _booking(db_session, traveler, tour)
    assert (await _send(client, await make_user(db_session), done, rating=1)).status_code == 404
    booking_id = uuid7()
    r = await client.post(
        f"/api/v1/bookings/{booking_id}/reviews", headers=auth_headers(traveler), json={"rating": 5}
    )
    assert r.status_code == 404
    assert await _rating(client, tour) == ("0.00", 0)


async def test_reviewing_still_works_after_the_tour_went_offline(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    tour.status = TourStatus.archived
    await db_session.flush()
    assert (await _send(client, traveler, booking, rating=3)).status_code == 201
    assert (await client.get(f"/api/v1/tours/{tour.id}/reviews")).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"rating": 0},
        {"rating": 6},
        {"rating": 4.5},
        {"rating": "5"},
        {"rating": True},
        {"rating": None},
        {"rating": 5, "comment": "x" * 2001},
        {"rating": 5, "comment": "bad\x00byte"},
        {"rating": 5, "comment": "  "},
        {"rating": 5, "status": "visible"},
        {"rating": 5, "tour_id": str(uuid7())},
    ],
)
async def test_invalid_reviews(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour, body: dict[str, Any]
) -> None:
    booking = await _booking(db_session, traveler, tour)
    assert (await _send(client, traveler, booking, **body)).status_code == 422


async def test_public_list(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour
) -> None:
    single = await make_user(db_session, name="Cher")
    other_user = await make_user(db_session)
    for user, rating in ((other_user, 5), (single, 4), (traveler, 3)):
        booking = await _booking(db_session, user, tour)
        assert (await _send(client, user, booking, rating=rating)).status_code == 201
    other = await make_tour(
        db_session, await make_provider(db_session), status=TourStatus.published
    )
    assert (
        await _send(client, traveler, await _booking(db_session, traveler, other), rating=1)
    ).status_code == 201

    url = f"/api/v1/tours/{tour.id}/reviews"
    page = (await client.get(url, params={"limit": 2})).json()
    assert [(i["rating"], i["reviewer_name"]) for i in page["items"]] == [
        (3, "Mona H."),
        (4, "Cher"),
    ]
    assert set(page["items"][0]) == {
        "id", "rating", "comment", "reviewer_name", "confirmed", "created_at",
    }  # fmt: skip
    rest = await client.get(url, params={"cursor": page["page"]["next_cursor"]})
    assert [i["rating"] for i in rest.json()["items"]] == [5]
    for secret in ("mona-login", "Adel", str(traveler.id)):
        assert secret not in rest.text
    assert (await client.get(f"/api/v1/tours/{uuid7()}/reviews")).status_code == 404


async def test_hide_and_restore(
    client: AsyncClient, db_session: AsyncSession, traveler: User, admin: User, tour: Tour
) -> None:
    h = auth_headers(admin)
    booking = await _booking(db_session, traveler, tour)
    bad = (await _send(client, traveler, booking, rating=1, comment="Spam")).json()["id"]
    other = await make_user(db_session, google=True)
    await _send(client, other, await _booking(db_session, other, tour), rating=4)
    assert await _rating(client, tour) == ("2.50", 2)

    r = await client.post(f"{ADMIN}/{bad}/hide", headers=h)
    assert (r.status_code, r.json()["status"]) == (200, "hidden")
    assert await _rating(client, tour) == ("4.00", 1)
    public = (await client.get(f"/api/v1/tours/{tour.id}/reviews")).json()["items"]
    assert [i["rating"] for i in public] == [4]
    r = await client.post(f"{ADMIN}/{bad}/hide", headers=h)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "INVALID_STATE_TRANSITION")
    r = await _send(client, traveler, booking, rating=1)  # hiding is not a second chance
    assert r.json()["error"]["code"] == "REVIEW_ALREADY_EXISTS"

    assert (await client.post(f"{ADMIN}/{bad}/restore", headers=h)).json()["status"] == "visible"
    assert await _rating(client, tour) == ("2.50", 2)
    assert (await client.post(f"{ADMIN}/{bad}/restore", headers=h)).status_code == 409
    assert (await client.post(f"{ADMIN}/{uuid7()}/hide", headers=h)).status_code == 404

    for item in (await client.get(ADMIN, headers=h)).json()["items"]:
        assert (await client.post(f"{ADMIN}/{item['id']}/hide", headers=h)).status_code == 200
    assert await _rating(client, tour) == ("0.00", 0)  # back to zero, never null

    stmt = (
        select(AuditEvent.action, AuditEvent.changes)
        .where(AuditEvent.entity_type == "review")
        .order_by(AuditEvent.id)
        .limit(2)
    )
    assert [tuple(row) for row in await db_session.execute(stmt)] == [
        ("review.hidden", {"status": ["visible", "hidden"]}),
        ("review.restored", {"status": ["hidden", "visible"]}),
    ]


async def test_admin_list_and_filters(
    client: AsyncClient, db_session: AsyncSession, traveler: User, admin: User, tour: Tour
) -> None:
    h = auth_headers(admin)
    other = await make_tour(
        db_session, await make_provider(db_session), status=TourStatus.published
    )
    ids = []
    someone = await make_user(db_session)
    for user, target, rating in ((someone, tour, 1), (traveler, tour, 5), (traveler, other, 5)):
        booking = await _booking(db_session, user, target)
        ids.append((await _send(client, user, booking, rating=rating)).json()["id"])
    await client.post(f"{ADMIN}/{ids[0]}/hide", headers=h)

    async def listed(**params: Any) -> list[str]:
        r = await client.get(ADMIN, headers=h, params=params)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["items"]]

    assert await listed() == ids[::-1]
    assert await listed(status="hidden") == [ids[0]]
    assert await listed(tour_id=str(tour.id)) == [ids[1], ids[0]]
    assert await listed(rating=5) == [ids[2], ids[1]]
    item = (await client.get(ADMIN, headers=h)).json()["items"][0]
    assert item["traveler"]["email"] == "mona-login@example.com"
    assert item["tour"]["title"] == other.title


async def test_sort_by_rating_follows_reviews(
    client: AsyncClient, db_session: AsyncSession, traveler: User, tour: Tour
) -> None:
    better = await make_tour(
        db_session, await make_provider(db_session), status=TourStatus.published
    )
    await _send(client, traveler, await _booking(db_session, traveler, tour), rating=3)
    await _send(client, traveler, await _booking(db_session, traveler, better), rating=5)
    r = await client.get("/api/v1/tours", params={"sort": "rating"})
    assert [t["id"] for t in r.json()["items"][:2]] == [str(better.id), str(tour.id)]
