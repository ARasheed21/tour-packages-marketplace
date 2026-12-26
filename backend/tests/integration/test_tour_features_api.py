"""A provider answers which features a tour has, also while it is live."""

import asyncio
from collections.abc import Sequence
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
from app.tour_features import FEATURES, Feature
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
    r = await client.patch(_url(tour), headers=auth_headers(provider), json={"answers": given})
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
    await client.patch(_url(tour), headers=h, json={"answers": given})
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
    for body, after, entries in (
        ({}, {}, 0),
        ({"hotel_pickup": None}, {}, 0),
        ({"hotel_pickup": True}, {"hotel_pickup": True}, 1),
        ({"hotel_pickup": True}, {"hotel_pickup": True}, 1),
        ({}, {"hotel_pickup": True}, 1),
        ({"hotel_pickup": None}, {}, 2),
    ):
        r = await client.patch(_url(tour), headers=h, json={"answers": body})
        assert (r.status_code, r.json()["features"]) == (200, after)
        assert len(await _events(db_session, tour)) == entries


async def test_an_old_page_leaves_the_other_answers_alone(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    """Two devices are open. Each saves one answer, without having seen the other's."""
    tour = await make_tour(db_session, provider, status=S.published)
    h = auth_headers(provider)
    await client.patch(_url(tour), headers=h, json={"answers": {"private_tour": False}})
    r = await client.patch(_url(tour), headers=h, json={"answers": {"hotel_pickup": True}})
    assert r.json()["features"] == {"hotel_pickup": True, "private_tour": False}


@pytest.mark.parametrize(
    "bad",
    [
        {"answers": {"free_beer": True}},
        {"answers": {"hotel_pickup": "yes"}},
        {"answers": {"hotel_pickup": 1}},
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
    r = await client.patch(_url(tour), headers=auth_headers(provider), json=bad)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")
    assert len(r.text) < 10_000
    if "free_beer" in str(bad):
        assert "free_beer" in r.text


async def test_the_tour_of_someone_else(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, await make_provider(db_session), status=S.published)
    r = await client.patch(_url(tour), headers=auth_headers(provider), json={"answers": {}})
    assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")


async def test_two_requests_at_once_are_not_mixed(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as s:
        provider = await make_provider(s)
        tour = await make_tour(s, provider, status=S.published, with_image=False)
        await s.commit()
    first, both, last = (dict.fromkeys(f.key for f in part) for part in _thirds())
    # They overlap in the middle, and each has answers that the other lacks.
    yes, no = dict.fromkeys(first | both, True), dict.fromkeys(both | last, False)

    async def save(given: dict[str, bool]) -> None:
        async with sessions() as s:
            await TourService(s).set_features(provider, tour.id, given)

    for _ in range(5):
        await asyncio.gather(*(save(given) for given in [yes, no] * 3))
        async with sessions() as s:
            fresh = await TourRepository(s).get(tour.id)
            assert fresh is not None and answers(fresh) in (yes | no, no | yes)


def _thirds() -> list[Sequence[Feature]]:
    return [FEATURES[:5], FEATURES[5:10], FEATURES[10:]]
