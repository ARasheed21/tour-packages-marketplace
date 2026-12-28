"""GET /api/v1/admin/search/report: what the search did not find."""

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.models_registry import SEARCH_TABLES
from app.modules.users.models import UserRole
from app.search_config import DAY_LIMIT_NEURONS
from tests.factories import make_user
from tests.helpers import auth_headers

URL = "/api/v1/admin/search/report"
DAY = timedelta(days=1)


async def report(client: AsyncClient, session: AsyncSession, **params: Any) -> dict[str, Any]:
    admin = await make_user(session, role=UserRole.admin)
    r = await client.get(URL, params=params, headers=auth_headers(admin))
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def day(session: AsyncSession, ago: int, **counts: Any) -> None:
    today = utc_now().date()
    await session.execute(insert(SEARCH_TABLES.usage).values(day=today - ago * DAY, **counts))
    await session.commit()


async def typed(
    session: AsyncSession, sentence: str, results: int | None, hits: int = 1, ago: float = 0
) -> None:
    at = utc_now() - ago * DAY
    key = f"{sentence}-{ago}".ljust(64)[:64]
    values = {"key": key, "sentence": sentence, "results": results, "hits": hits}
    await session.execute(
        insert(SEARCH_TABLES.answers).values(**values, created_at=at, last_used_at=at)
    )
    await session.commit()


async def test_without_a_search_everything_is_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    assert await report(client, db_session) == {
        "days": 30, "searches": 0, "without_ai": 0, "found_nothing": 0, "neurons_today": 0,
        "neurons_per_day": DAY_LIMIT_NEURONS, "not_found": [],
    }  # fmt: skip


async def test_the_days_are_added_up(client: AsyncClient, db_session: AsyncSession) -> None:
    await day(db_session, 0, neurons="12.34", searches=5, without_ai=1, found_nothing=2)
    await day(db_session, 6, neurons="100", searches=10, without_ai=2, found_nothing=3)
    await day(db_session, 7, neurons="100", searches=100)
    week = await report(client, db_session, days=7)
    assert (week["searches"], week["without_ai"], week["found_nothing"]) == (15, 3, 5)
    assert week["neurons_today"] == 12.34
    assert (await report(client, db_session, days=8))["searches"] == 115


async def test_the_most_frequent_sentences_that_found_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await typed(db_session, "sushi in tokyo", 0, hits=3)
    await typed(db_session, "a desert trip", 4, hits=50)
    await typed(db_session, "never answered", None, hits=9)
    await typed(db_session, "northern lights", 0, hits=7)
    await typed(db_session, "too long ago", 0, hits=9, ago=8)
    found = (await report(client, db_session, days=7))["not_found"]
    assert found == [
        {"sentence": "northern lights", "searches": 7},
        {"sentence": "sushi in tokyo", "searches": 3},
    ]


async def test_a_sentence_is_listed_once_and_by_its_last_answer(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A new month or model makes another row for the same sentence."""
    await typed(db_session, "northern lights", 0, hits=2, ago=5)
    await typed(db_session, "northern lights", 0, hits=3)
    await typed(db_session, "siwa", 0, hits=9, ago=5)
    await typed(db_session, "siwa", 2, hits=1)  # there is a tour by now
    found = (await report(client, db_session))["not_found"]
    assert found == [{"sentence": "northern lights", "searches": 5}]


async def test_at_most_twenty_sentences(client: AsyncClient, db_session: AsyncSession) -> None:
    for i in range(22):
        await typed(db_session, f"place {i:02}", 0, hits=100 - i)
    found = (await report(client, db_session))["not_found"]
    assert [f["sentence"] for f in found] == [f"place {i:02}" for i in range(20)]


@pytest.mark.parametrize("days", [0, 91, "x"])
async def test_a_wrong_period_is_refused(
    client: AsyncClient, db_session: AsyncSession, days: Any
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    r = await client.get(URL, params={"days": days}, headers=auth_headers(admin))
    assert r.status_code == 422
