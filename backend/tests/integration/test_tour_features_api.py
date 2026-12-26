"""A provider answers which features a tour has, also while it is live."""

import asyncio
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.audit.models import AuditEvent
from app.modules.tours.features import answers
from app.modules.tours.models import Tour, TourStatus
from app.modules.tours.repository import TourRepository
from app.modules.tours.service import TourService
from app.modules.users.models import User, UserRole
from app.tour_features import FEATURES
from tests.factories import make_provider, make_tour, make_user
from tests.helpers import auth_headers

S = TourStatus


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


def _url(tour: Tour) -> str:
    return f"/api/v1/provider/tours/{tour.id}/features"


async def _events(session: AsyncSession, tour: Tour) -> list[AuditEvent]:
    return list(await session.scalars(select(AuditEvent).where(AuditEvent.entity_id == tour.id)))


@pytest.mark.parametrize("status", TourStatus)
async def test_answering_needs_no_new_approval(
    client: AsyncClient, db_session: AsyncSession, provider: User, status: TourStatus
) -> None:
    tour = await make_tour(db_session, provider, status=status)
    given = {"pets_allowed": False, "hotel_pickup": True}
    r = await client.put(_url(tour), headers=auth_headers(provider), json={"answers": given})
    events = await _events(db_session, tour)
    if status in (S.pending_review, S.hidden, S.archived):
        assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_NOT_EDITABLE")
        assert events == []
        return
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["features"]) == (status, given)
    (event,) = events
    assert (event.action, event.actor_id) == ("tour.features_changed", provider.id)
    assert event.changes == {"hotel_pickup": [None, True], "pets_allowed": [None, False]}


async def test_the_owner_and_admins_see_every_answer(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider, status=S.published)
    given = {"hotel_pickup": True, "pets_allowed": False}
    h = auth_headers(provider)
    await client.put(_url(tour), headers=h, json={"answers": given})
    admin = auth_headers(await make_user(db_session, role=UserRole.admin))
    for url, headers in (("/api/v1/provider/tours", h), ("/api/v1/admin/tours", admin)):
        one = await client.get(f"{url}/{tour.id}", headers=headers)
        assert one.json()["features"] == given
        (listed,) = (await client.get(url, headers=headers)).json()["items"]
        assert listed["features"] == given


async def test_the_same_answers_again_change_nothing(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider, status=S.published)
    h = auth_headers(provider)
    for body, entries in (
        ({}, 0),
        ({"hotel_pickup": True}, 1),
        ({"hotel_pickup": True}, 1),
        ({}, 2),
    ):
        r = await client.put(_url(tour), headers=h, json={"answers": body})
        assert (r.status_code, r.json()["features"]) == (200, body)
        assert len(await _events(db_session, tour)) == entries


@pytest.mark.parametrize(
    "bad",
    [
        {"answers": {"free_beer": True}},
        {"answers": {"hotel_pickup": None}},
        {"answers": {"hotel_pickup": "maybe"}},
        {"answers": {"Hotel_Pickup": True}},
        {"answers": {f"x{i}": True for i in range(1000)}},
        {"answers": ["hotel_pickup"]},
        {},
        {"answers": {}, "status": "published"},
    ],
)
async def test_other_answers_are_refused(
    client: AsyncClient, db_session: AsyncSession, provider: User, bad: dict[str, Any]
) -> None:
    tour = await make_tour(db_session, provider, status=S.published)
    r = await client.put(_url(tour), headers=auth_headers(provider), json=bad)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")
    assert len(r.text) < 10_000
    if "free_beer" in str(bad):
        assert "free_beer" in r.text


async def test_the_tour_of_someone_else(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, await make_provider(db_session), status=S.published)
    r = await client.put(_url(tour), headers=auth_headers(provider), json={"answers": {}})
    assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")


async def test_two_requests_at_once_leave_one_complete_set(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as s:
        provider = await make_provider(s)
        tour = await make_tour(s, provider, status=S.published, with_image=False)
        await s.commit()
    keys = [f.key for f in FEATURES]
    # They overlap, and each has answers that the other lacks.
    sets = [dict.fromkeys(keys[:10], True), dict.fromkeys(keys[5:], False)]

    async def save(given: dict[str, bool]) -> None:
        async with sessions() as s:
            await TourService(s).set_features(provider, tour.id, given)

    for _ in range(5):
        await asyncio.gather(*(save(given) for given in sets * 3))
        async with sessions() as s:
            fresh = await TourRepository(s).get(tour.id)
            assert fresh is not None and answers(fresh) in sets
