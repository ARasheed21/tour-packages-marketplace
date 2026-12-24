"""The provider chooses a policy for a tour, and a booking gets the one its traveler saw."""

import asyncio
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.core.errors import AppError
from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking
from app.modules.bookings.repository import BookingRepository
from app.modules.bookings.schemas import BookingCreate
from app.modules.bookings.service import BookingService
from app.modules.cancellation.models import CancellationPolicy
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.tours.service import TourService
from app.modules.users.models import User
from tests.factories import make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

S = TourStatus


async def policy(session: AsyncSession, name: str) -> CancellationPolicy:
    stmt = select(CancellationPolicy).where(CancellationPolicy.name == name)
    return (await session.execute(stmt)).scalar_one()


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


def _url(tour: Tour) -> str:
    return f"/api/v1/provider/tours/{tour.id}/cancellation-policy"


async def test_the_list_has_what_can_be_chosen(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    (await policy(db_session, "Moderate")).is_active = False
    await db_session.flush()
    r = await client.get("/api/v1/cancellation-policies", headers=auth_headers(provider))
    assert [(p["name"], p["is_default"]) for p in r.json()] == [
        ("Flexible", True),
        ("Strict", False),
    ]
    assert r.json()[1]["rules"][0] == {"min_hours_before": 336, "penalty_percent": 0}


@pytest.mark.parametrize("status", TourStatus)
async def test_choosing_needs_no_new_approval(
    client: AsyncClient, db_session: AsyncSession, provider: User, status: TourStatus
) -> None:
    tour = await make_tour(db_session, provider, status=status)
    strict = await policy(db_session, "Strict")
    r = await client.put(
        _url(tour), headers=auth_headers(provider), json={"policy_id": str(strict.id)}
    )
    events = list(
        await db_session.scalars(select(AuditEvent).where(AuditEvent.entity_id == tour.id))
    )
    if status in (S.pending_review, S.hidden, S.archived):
        assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_NOT_EDITABLE")
        assert events == []
        return
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["cancellation_terms"]["name"]) == (status, "Strict")
    (event,) = events
    assert (event.action, event.actor_id) == ("tour.policy_changed", provider.id)
    assert event.changes == {"cancellation_policy": ["Flexible", "Strict"]}
    assert event.metadata_ == {"policy_id": str(strict.id)}


async def test_an_inactive_policy_can_only_be_kept(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    strict = await policy(db_session, "Strict")
    using = await make_tour(db_session, provider, cancellation_policy_id=strict.id)
    other = await make_tour(db_session, provider)
    strict.is_active = False
    await db_session.flush()
    h, body = auth_headers(provider), {"policy_id": str(strict.id)}
    r = await client.put(_url(using), headers=h, json=body)
    assert r.status_code == 200 and r.json()["cancellation_terms"]["name"] == "Strict"
    r = await client.put(_url(other), headers=h, json=body)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "CANCELLATION_POLICY_INACTIVE")
    r = await client.put(_url(other), headers=h, json={"policy_id": str(uuid7())})
    assert r.status_code == 404
    assert not list(
        await db_session.scalars(select(AuditEvent).where(AuditEvent.action.like("tour.%")))
    )


# --- the check at booking ------------------------------------------------------------


def _request(tour: Tour, date: TourDate, seen: Any = None) -> dict[str, Any]:
    body = {
        "tour_id": str(tour.id),
        "tour_date_id": str(date.id),
        "number_of_travelers": 2,
        "contact_name": "Mona",
        "contact_email": "mona@example.com",
    }
    return body | ({"cancellation_policy_id": str(seen)} if seen else {})


async def test_a_booking_gets_the_policy_its_traveler_saw(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    flexible, strict = await policy(db_session, "Flexible"), await policy(db_session, "Strict")
    tour = await make_tour(db_session, provider, status=S.published)
    date = await make_tour_date(db_session, tour, days_from_now=30)
    h = auth_headers(await make_user(db_session))
    first = await client.post(
        "/api/v1/bookings",
        headers=h | {"Idempotency-Key": "k1"},
        json=_request(tour, date, flexible.id),
    )
    assert first.status_code == 201, first.text
    r = await client.put(
        _url(tour), headers=auth_headers(provider), json={"policy_id": str(strict.id)}
    )
    assert r.status_code == 200

    r = await client.post("/api/v1/bookings", headers=h, json=_request(tour, date, flexible.id))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "CANCELLATION_POLICY_CHANGED")
    terms = r.json()["error"]["details"]["cancellation_terms"]
    assert terms == (await client.get(f"/api/v1/tours/{tour.id}")).json()["cancellation_terms"]
    assert terms["name"] == "Strict"
    await db_session.refresh(date)
    assert date.reserved_capacity == 2  # nothing was held for the refused one

    # The first request again: it was made, whatever the tour's policy is now.
    again = await client.post(
        "/api/v1/bookings",
        headers=h | {"Idempotency-Key": "k1"},
        json=_request(tour, date, flexible.id),
    )
    assert again.json()["id"] == first.json()["id"]
    assert again.json()["cancellation_terms"]["name"] == "Flexible"
    # The same key with another policy is another request.
    r = await client.post(
        "/api/v1/bookings",
        headers=h | {"Idempotency-Key": "k1"},
        json=_request(tour, date, strict.id),
    )
    assert (r.status_code, r.json()["error"]["code"]) == (409, "IDEMPOTENCY_CONFLICT")

    # Seen and right, or not sent at all, as an old browser tab does.
    for seen in (strict.id, None):
        await db_session.execute(update(Booking).values(status="accepted"))
        r = await client.post("/api/v1/bookings", headers=h, json=_request(tour, date, seen))
        assert r.status_code == 201, r.text
        assert r.json()["cancellation_terms"]["name"] == "Strict"


Sessions = async_sessionmaker[AsyncSession]


async def _published(sessions: Sessions) -> tuple[User, User, Tour, TourDate, dict[str, Any]]:
    async with sessions() as s:
        provider, traveler = await make_provider(s), await make_user(s)
        tour = await make_tour(s, provider, status=S.published)
        date = await make_tour_date(s, tour, days_from_now=30, capacity=100)
        ids = {p.name: p.id for p in await s.scalars(select(CancellationPolicy))}
        await s.commit()
    return provider, traveler, tour, date, ids


async def test_choosing_waits_for_a_booking_in_progress(sessions: Sessions) -> None:
    provider, traveler, tour, date, ids = await _published(sessions)
    body = BookingCreate.model_validate(_request(tour, date, ids["Flexible"]))
    async with sessions() as booking, sessions() as choosing:
        assert await BookingRepository(booking).lock_public_tour(tour.id) is not None
        task = asyncio.create_task(
            TourService(choosing).choose_policy(provider, tour.id, ids["Strict"])
        )
        await asyncio.sleep(0.4)
        assert not task.done()
        made = await BookingService(booking).create(traveler, body, None)
        assert made.terms.name == "Flexible"
        await task
    async with sessions() as s:
        fresh = await s.get(Tour, tour.id)
        assert fresh is not None and fresh.cancellation_policy_id == ids["Strict"]


async def test_choosing_while_our_team_hides_the_tour(sessions: Sessions) -> None:
    provider, _, tour, _, ids = await _published(sessions)
    async with sessions() as hiding, sessions() as choosing:
        own = await hiding.get_one(Tour, tour.id, with_for_update=True)
        own.status = S.hidden
        await hiding.flush()
        task = asyncio.create_task(
            TourService(choosing).choose_policy(provider, tour.id, ids["Strict"])
        )
        await asyncio.sleep(0.4)
        assert not task.done()
        await hiding.commit()
        with pytest.raises(AppError) as refused:
            await task
    assert refused.value.code == "TOUR_NOT_EDITABLE"


async def test_a_policy_change_while_travelers_book(sessions: Sessions) -> None:
    provider, _, tour, date, ids = await _published(sessions)

    async def book(user: User, seen: str) -> tuple[str, str]:
        body = BookingCreate.model_validate(_request(tour, date, ids[seen]))
        async with sessions() as s:
            try:
                return seen, (await BookingService(s).create(user, body, None)).terms.name
            except AppError as exc:
                return seen, exc.code

    async def choose(name: str) -> None:
        async with sessions() as s:
            await TourService(s).choose_policy(provider, tour.id, ids[name])

    for before, after in (("Flexible", "Strict"), ("Strict", "Flexible")):
        async with sessions() as s:  # new ones each time: nobody may request a date twice
            travelers = [await make_user(s) for _ in range(6)]
            await s.commit()
        results = await asyncio.gather(
            *(book(t, before) for t in travelers[:3]),
            choose(after),
            *(book(t, before) for t in travelers[3:]),
        )
        for result in results:
            if result is not None:
                seen, got = result
                assert got in (seen, "CANCELLATION_POLICY_CHANGED")
