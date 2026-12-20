"""The admin Media routes: usage, the list, and removing an item with a reason (Task M2.3)."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.contracts.media import MB
from app.core.clock import utc_now
from app.modules.audit.models import AuditEvent
from app.modules.media.api import cleanup_media
from app.modules.media.models import Media
from app.modules.tours.models import TourImage, TourStatus
from app.modules.users.models import User, UserRole
from tests.conftest import Drain
from tests.factories import make_media, make_provider, make_tour, make_tour_image, make_user
from tests.helpers import add_photo, auth_headers

ADMIN = "/api/v1/admin/media"


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


async def test_only_admins(client: AsyncClient, db_session: AsyncSession) -> None:
    provider = await make_provider(db_session)
    item = await make_media(db_session, provider)
    h = auth_headers(provider)
    assert (await client.get(ADMIN, headers=h)).status_code == 403
    assert (await client.get(f"{ADMIN}/usage", headers=h)).status_code == 403
    r = await client.request(
        "DELETE", f"{ADMIN}/{item.id}", headers=h, json={"reason_code": "other"}
    )
    assert r.status_code == 403
    assert (await client.get(ADMIN)).status_code == 401


async def test_usage_per_purpose(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    provider = await make_provider(db_session)
    await make_media(db_session, provider, size_bytes=3 * MB)
    await make_media(db_session, provider, size_bytes=2 * MB, width=10, height=10)
    await make_media(db_session, provider, status="failed", size_bytes=None)  # declared 1000
    await make_media(db_session, provider, status="deleted", size_bytes=9 * MB)  # not counted
    await make_media(db_session, provider, purpose="document", size_bytes=MB)
    r = await client.get(f"{ADMIN}/usage", headers=auth_headers(admin))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["budget_bytes"] == 5 * 1024 * MB
    assert body["used_bytes"] == 6 * MB + 1000
    assert body["used_percent"] == round(100 * (6 * MB + 1000) / (5 * 1024 * MB), 2)
    assert body["purposes"] == [
        {"purpose": "document", "count": 1, "bytes": MB, "failed": 0, "without_sizes": 1},
        {
            "purpose": "tour_photo",
            "count": 3,
            "bytes": 5 * MB + 1000,
            "failed": 1,
            "without_sizes": 1,
        },
    ]


async def test_the_list_and_its_filters(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    first, second = await make_provider(db_session), await make_provider(db_session)
    free = await make_media(db_session, first)
    tour = await make_tour(db_session, first, with_image=False)
    used = (await make_tour_image(db_session, tour, first)).media_id
    failed = await make_media(db_session, second, status="failed", error_code="corrupt")
    await make_media(db_session, second, status="deleted")
    h = auth_headers(admin)

    async def ids(**params: str) -> list[str]:
        r = await client.get(ADMIN, headers=h, params=params)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["items"]]

    assert await ids() == [str(failed.id), str(used), str(free.id)]  # newest first
    assert await ids(status="failed") == [str(failed.id)]
    assert len(await ids(status="deleted")) == 1
    assert await ids(owner_id=str(first.id)) == [str(used), str(free.id)]
    assert await ids(attached="true") == [str(used)]
    assert await ids(attached="false") == [str(failed.id), str(free.id)]
    assert await ids(purpose="document") == []

    page = (await client.get(ADMIN, headers=h, params={"limit": 2})).json()
    assert page["page"]["total"] == 3 and page["page"]["next_cursor"]
    rest = await client.get(ADMIN, headers=h, params={"cursor": page["page"]["next_cursor"]})
    assert [i["id"] for i in rest.json()["items"]] == [str(free.id)]

    row = (await client.get(ADMIN, headers=h, params={"status": "failed"})).json()["items"][0]
    assert row["error_code"] == "corrupt" and row["preview_url"] is None
    row = (await client.get(ADMIN, headers=h, params={"attached": "true"})).json()["items"][0]
    assert (row["attached_type"], row["attached_id"]) == ("tour", str(tour.id))
    assert row["preview_url"].startswith("http://test/media/")


async def test_removing_a_tour_photo(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    admin: User,
    drain: Drain,
    media_root: Path,
) -> None:
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider, with_image=False)
    kept = (await add_photo(client, provider, tour.id, drain)).json()
    gone = (await add_photo(client, provider, tour.id, drain)).json()
    tour.status = TourStatus.published  # removing works on a live tour too
    tour.published_at = utc_now()
    await db_session.flush()

    r = await client.request(
        "DELETE",
        f"{ADMIN}/{gone['media_id']}",
        headers=auth_headers(admin),
        json={"reason_code": "inappropriate"},
    )
    assert r.status_code == 204, r.text
    images = (await db_session.execute(select(TourImage.id))).scalars().all()
    assert [str(i) for i in images] == [kept["id"]]
    detail = await client.get(f"/api/v1/tours/{tour.id}")
    assert [i["id"] for i in detail.json()["images"]] == [kept["id"]]

    event = (
        await db_session.execute(select(AuditEvent).where(AuditEvent.action == "media.removed"))
    ).scalar_one()
    assert (event.entity_type, str(event.entity_id)) == ("media", gone["media_id"])
    assert event.actor_id == admin.id and event.reason == "inappropriate"
    assert event.metadata_ is not None
    assert event.metadata_["attached_type"] == "tour"
    assert event.metadata_["attached_id"] == str(tour.id)
    assert event.metadata_["owner_id"] == str(provider.id)

    # Gone for everyone; the files go with the next cleanup.
    again = await client.request(
        "DELETE", f"{ADMIN}/{gone['media_id']}", headers=auth_headers(admin), json={}
    )
    assert again.status_code == 422
    r = await client.request(
        "DELETE",
        f"{ADMIN}/{gone['media_id']}",
        headers=auth_headers(admin),
        json={"reason_code": "other"},
    )
    assert r.status_code == 404
    await cleanup_media(app.state.worker.sessions, app.state.media, utc_now())
    assert await db_session.get(Media, gone["media_id"]) is None
    left = [p for p in media_root.rglob("*") if p.is_file()]  # noqa: ASYNC240
    assert len(left) == 3 and all(kept["media_id"] in str(p) for p in left)


async def test_removing_an_unused_item_and_bad_requests(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    provider = await make_provider(db_session)
    free = await make_media(db_session, provider)
    h = auth_headers(admin)
    bad = await client.request("DELETE", f"{ADMIN}/{free.id}", headers=h, json={"reason_code": "x"})
    assert bad.status_code == 422
    missing = await client.request(
        "DELETE", f"{ADMIN}/{uuid7()}", headers=h, json={"reason_code": "other"}
    )
    assert missing.status_code == 404
    r = await client.request(
        "DELETE", f"{ADMIN}/{free.id}", headers=h, json={"reason_code": "copyright"}
    )
    assert r.status_code == 204
    await db_session.refresh(free)
    assert free.status == "deleted"
    event = (
        await db_session.execute(select(AuditEvent).where(AuditEvent.entity_id == free.id))
    ).scalar_one()
    assert event.metadata_ is not None and "attached_type" not in event.metadata_


async def test_an_item_used_by_something_unknown_stays(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    provider = await make_provider(db_session)
    item = await make_media(db_session, provider, attached_type="banner", attached_id=uuid7())
    r = await client.request(
        "DELETE", f"{ADMIN}/{item.id}", headers=auth_headers(admin), json={"reason_code": "other"}
    )
    assert (r.status_code, r.json()["error"]["code"]) == (409, "MEDIA_ALREADY_ATTACHED")
