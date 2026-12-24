"""How many tours a provider can have, and how far ahead their dates can be."""

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_today
from app.modules.tours.models import TourStatus
from tests.factories import make_provider, make_tour, make_tour_date
from tests.helpers import auth_headers

TOURS = "/api/v1/provider/tours"


async def test_a_provider_has_a_limited_number_of_tours(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.modules.tours.service.MAX_TOURS", 2)
    provider, other = await make_provider(db_session), await make_provider(db_session)
    await make_tour(db_session, provider, status=TourStatus.published)

    async def create(user: Any) -> Any:
        return await client.post(
            TOURS, headers=auth_headers(user), json={"title": "Nile by felucca"}
        )

    draft = await create(provider)
    assert draft.status_code == 201, draft.text
    r = await create(provider)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "TOO_MANY_TOURS")
    assert r.json()["error"]["details"] == {"limit": 2}
    assert (await create(other)).status_code == 201
    # Deleting a draft makes room.
    r = await client.delete(f"{TOURS}/{draft.json()['id']}", headers=auth_headers(provider))
    assert r.status_code == 204
    assert (await create(provider)).status_code == 201


async def test_dates_are_at_most_two_years_ahead(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider, status=TourStatus.published)

    async def add(date: str) -> Any:
        return await client.post(
            f"{TOURS}/{tour.id}/dates",
            headers=auth_headers(provider),
            json={"date": date, "capacity": 5},
        )

    assert (await add((utc_today() + timedelta(days=728)).isoformat())).status_code == 201
    for far in ((utc_today() + timedelta(days=732)).isoformat(), "9999-12-31"):
        r = await add(far)
        assert (r.status_code, r.json()["error"]["code"]) == (422, "DATE_TOO_FAR")


async def test_the_public_list_of_dates_has_an_end(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.modules.tours.browse.MAX_DATES_SHOWN", 2)
    tour = await make_tour(db_session, await make_provider(db_session), status=TourStatus.published)
    dates = [await make_tour_date(db_session, tour, days_from_now=d) for d in (9, 7, 8)]
    r = await client.get(f"/api/v1/tours/{tour.id}/dates")
    assert [d["id"] for d in r.json()] == [str(dates[1].id), str(dates[2].id)]
