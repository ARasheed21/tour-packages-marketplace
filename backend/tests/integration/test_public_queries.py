"""How often the public pages ask the database. Each question costs a round trip and about 3 ms of
the API's processor, which is what ran out first in the load test (docs/adr/0019)."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import User
from tests.factories import make_provider, make_tour, make_tour_date, make_tour_image

URL = "/api/v1/tours"


@pytest.fixture
async def asked(engine: AsyncEngine) -> AsyncIterator[list[str]]:
    found: list[str] = []

    def note(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        if not statement.startswith(("SAVEPOINT", "RELEASE", "ROLLBACK")):
            found.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", note)
    yield found
    event.remove(engine.sync_engine, "before_cursor_execute", note)


async def _tour(session: AsyncSession, provider: User | None = None) -> Tour:
    provider = provider or await make_provider(session)
    tour = await make_tour(session, provider, status=TourStatus.published)
    for place in (1, 2):
        await make_tour_image(session, tour, provider, sort_order=place)
    await make_tour_date(session, tour)
    return tour


async def _get(client: AsyncClient, session: AsyncSession, asked: list[str], url: str) -> Any:
    """The answer, read by a session that knows nothing yet, as in a real request."""
    await session.flush()
    session.expunge_all()
    asked.clear()
    r = await client.get(url)
    assert r.status_code == 200, r.text
    return r.json()


async def test_the_list_asks_as_often_for_many_tours_as_for_one(
    client: AsyncClient, db_session: AsyncSession, asked: list[str]
) -> None:
    await _tour(db_session)
    assert len((await _get(client, db_session, asked, URL))["items"]) == 1
    # The tours with all that belongs to one of them, the photos, their files, the prices.
    assert len(asked) == 4, asked
    for _ in range(4):
        await _tour(db_session)
    assert len((await _get(client, db_session, asked, URL))["items"]) == 5
    assert len(asked) == 4, asked


async def test_the_list_reads_only_what_a_card_shows(
    client: AsyncClient, db_session: AsyncSession, asked: list[str]
) -> None:
    await _tour(db_session)
    await _get(client, db_session, asked, URL)
    assert "tours.title" in asked[0]
    for column in ("tours.description", "tours.meeting_point", "provider_profiles.contact_email"):
        assert column not in asked[0]


async def test_the_tour_page(
    client: AsyncClient, db_session: AsyncSession, asked: list[str]
) -> None:
    tour = await _tour(db_session)
    body = await _get(client, db_session, asked, f"{URL}/{tour.id}")
    assert len(body["images"]) == 3
    # The tour, its photos, its features, the rules of its cancellation policy, the files.
    assert len(asked) == 5, asked


async def test_the_dates_and_the_reviews_read_little_of_the_tour(
    client: AsyncClient, db_session: AsyncSession, asked: list[str]
) -> None:
    tour = await _tour(db_session)
    assert len(await _get(client, db_session, asked, f"{URL}/{tour.id}/dates")) == 1
    assert len(asked) == 2, asked
    await _get(client, db_session, asked, f"{URL}/{tour.id}/reviews")
    assert not any("tour_images" in a or "cancellation_policies" in a for a in asked), asked
