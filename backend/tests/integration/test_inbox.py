"""The signed-in user's inbox (spec D§10)."""

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.notifications import Category, Priority
from app.core.clock import utc_now
from app.modules.notifications.models import Notification
from app.modules.users.models import User
from tests.factories import make_user
from tests.helpers import auth_headers

URL = "/api/v1/notifications"


async def _add(
    session: AsyncSession, user: User, title: str, *, in_app: bool = True, ago: int = 0
) -> Notification:
    n = Notification(
        recipient_id=str(user.id),
        type="booking_accepted",
        category=Category.bookings,
        priority=Priority.high,
        data={},
        title=title,
        body=f"{title} body",
        link="/account/bookings/1",
        in_app=in_app,
        idempotency_key=f"test:{title}:{user.id}",
        created_at=utc_now() - timedelta(minutes=ago),
    )
    session.add(n)
    await session.flush()
    return n


@pytest.fixture
async def sara(db_session: AsyncSession) -> User:
    return await make_user(db_session)


@pytest.fixture
async def omar(db_session: AsyncSession) -> User:
    return await make_user(db_session)


async def _titles(client: AsyncClient, user: User, query: str = "") -> list[str]:
    r = await client.get(f"{URL}{query}", headers=auth_headers(user))
    assert r.status_code == 200, r.text
    return [item["title"] for item in r.json()["items"]]


async def test_lists_only_own_in_app_notifications_newest_first(
    client: AsyncClient, db_session: AsyncSession, sara: User, omar: User
) -> None:
    await _add(db_session, sara, "old", ago=10)
    await _add(db_session, sara, "new", ago=1)
    await _add(db_session, sara, "email only", in_app=False)
    await _add(db_session, omar, "not hers")
    assert await _titles(client, sara) == ["new", "old"]
    r = await client.get(URL, headers=auth_headers(sara))
    item = r.json()["items"][0]
    assert set(item) == {"id", "type", "category", "title", "body", "link", "created_at", "read_at"}


async def test_pages_stay_stable_while_new_ones_arrive(
    client: AsyncClient, db_session: AsyncSession, sara: User
) -> None:
    for i in range(5):
        await _add(db_session, sara, f"n{i}", ago=10 - i)
    headers = auth_headers(sara)
    first = (await client.get(f"{URL}?limit=2", headers=headers)).json()
    assert [i["title"] for i in first["items"]] == ["n4", "n3"]
    await _add(db_session, sara, "newest")
    cursor = first["page"]["next_cursor"]
    second = (await client.get(f"{URL}?limit=2&cursor={cursor}", headers=headers)).json()
    assert [i["title"] for i in second["items"]] == ["n2", "n1"]
    cursor = second["page"]["next_cursor"]
    third = (await client.get(f"{URL}?limit=2&cursor={cursor}", headers=headers)).json()
    assert [i["title"] for i in third["items"]] == ["n0"]
    assert third["page"]["next_cursor"] is None
    r = await client.get(f"{URL}?cursor=not-a-cursor", headers=headers)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "INVALID_CURSOR")


async def test_unread_filter_count_and_reading(
    client: AsyncClient, db_session: AsyncSession, sara: User
) -> None:
    a = await _add(db_session, sara, "a", ago=2)
    await _add(db_session, sara, "b", ago=1)
    await _add(db_session, sara, "hidden", in_app=False)
    headers = auth_headers(sara)
    assert (await client.get(f"{URL}/unread-count", headers=headers)).json() == {"count": 2}
    r = await client.post(f"{URL}/{a.id}/read", headers=headers)
    assert r.status_code == 204
    await db_session.refresh(a)
    first_read = a.read_at
    assert first_read is not None
    assert (await client.post(f"{URL}/{a.id}/read", headers=headers)).status_code == 204
    await db_session.refresh(a)
    assert a.read_at == first_read  # read once, at the first time
    assert await _titles(client, sara, "?unread=true") == ["b"]
    assert (await client.get(f"{URL}/unread-count", headers=headers)).json() == {"count": 1}


async def test_someone_elses_notification_does_not_exist(
    client: AsyncClient, db_session: AsyncSession, sara: User, omar: User
) -> None:
    theirs = await _add(db_session, omar, "theirs")
    r = await client.post(f"{URL}/{theirs.id}/read", headers=auth_headers(sara))
    assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")
    await db_session.refresh(theirs)
    assert theirs.read_at is None


async def test_read_all_touches_only_own(
    client: AsyncClient, db_session: AsyncSession, sara: User, omar: User
) -> None:
    await _add(db_session, sara, "a")
    await _add(db_session, sara, "b")
    await _add(db_session, omar, "c")
    r = await client.post(f"{URL}/read-all", headers=auth_headers(sara))
    assert r.status_code == 204
    unread: Any = await db_session.scalars(
        select(Notification.title).where(Notification.read_at.is_(None))
    )
    assert list(unread) == ["c"]
    assert (await client.get(f"{URL}/unread-count", headers=auth_headers(sara))).json() == {
        "count": 0
    }


async def test_signed_out_callers_are_refused(client: AsyncClient) -> None:
    r = await client.get(URL)
    assert (r.status_code, r.json()["error"]["code"]) == (401, "UNAUTHENTICATED")
