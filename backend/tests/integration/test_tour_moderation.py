from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.modules.audit.models import AuditEvent
from app.modules.catalog.models import CatalogStatus
from app.modules.tours.models import TourStatus
from app.modules.users.models import ApprovalStatus, User, UserRole
from tests.factories import make_catalog, make_provider, make_tour, make_user
from tests.helpers import auth_headers

MINE = "/api/v1/provider/tours"
ADMIN = "/api/v1/admin/tours"


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


async def _events(session: AsyncSession, entity_id: Any) -> list[AuditEvent]:
    stmt = select(AuditEvent).where(AuditEvent.entity_id == entity_id).order_by(AuditEvent.id)
    return list((await session.execute(stmt)).scalars())


async def test_submit_lists_everything_missing(client: AsyncClient, provider: User) -> None:
    h = auth_headers(provider)
    tour = (await client.post(MINE, headers=h, json={"title": "Bare"})).json()
    r = await client.post(f"{MINE}/{tour['id']}/submit-review", headers=h)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "TOUR_INCOMPLETE"
    assert r.json()["error"]["details"] == {
        "missing": [
            "short_description",
            "description",
            "category_id",
            "destination_id",
            "duration_days",
            "price_per_person",
            "max_group_size",
            "meeting_point",
            "time_zone",
            "images",
        ]
    }


async def test_submit_needs_active_catalog(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    category, destination = await make_catalog(db_session)
    tour = await make_tour(db_session, provider, category=category, destination=destination)
    category.status = CatalogStatus.inactive
    await db_session.flush()
    url, h = f"{MINE}/{tour.id}/submit-review", auth_headers(provider)
    assert (await client.post(url, headers=h)).json()["error"]["code"] == "INVALID_CATEGORY"
    category.status = CatalogStatus.active
    destination.status = CatalogStatus.inactive
    await db_session.flush()
    assert (await client.post(url, headers=h)).json()["error"]["code"] == "INVALID_DESTINATION"


async def test_full_review_path(
    client: AsyncClient, db_session: AsyncSession, provider: User, admin: User
) -> None:
    tour = await make_tour(db_session, provider)
    mine, theirs = f"{MINE}/{tour.id}", f"{ADMIN}/{tour.id}"
    hp, ha = auth_headers(provider), auth_headers(admin)

    r = await client.post(f"{mine}/submit-review", headers=hp)
    assert (r.status_code, r.json()["status"]) == (200, "pending_review")

    assert (await client.post(f"{theirs}/reject", headers=ha, json={})).status_code == 422
    r = await client.post(f"{theirs}/reject", headers=ha, json={"reason": "Blurry photos"})
    assert (r.status_code, r.json()["status"]) == (200, "rejected")
    seen = (await client.get(mine, headers=hp)).json()
    assert seen["rejection_reason"] == "Blurry photos"

    assert (await client.patch(mine, headers=hp, json={"description": "Better"})).status_code == 200
    r = await client.post(f"{mine}/submit-review", headers=hp)
    assert r.json()["rejection_reason"] is None

    r = await client.post(f"{theirs}/approve", headers=ha)
    assert (r.status_code, r.json()["status"]) == (200, "published")
    first_published = r.json()["published_at"]
    assert first_published is not None

    assert (await client.post(f"{mine}/unpublish", headers=hp)).json()["status"] == "unpublished"
    await client.post(f"{mine}/submit-review", headers=hp)
    r = await client.post(f"{theirs}/approve", headers=ha)
    assert r.json()["published_at"] == first_published

    events = await _events(db_session, tour.id)
    assert [(e.action, e.actor_id) for e in events] == [
        ("tour.submitted", provider.id),
        ("tour.rejected", admin.id),
        ("tour.submitted", provider.id),
        ("tour.approved", admin.id),
        ("tour.unpublished", provider.id),
        ("tour.submitted", provider.id),
        ("tour.approved", admin.id),
    ]
    assert events[1].changes == {"status": ["pending_review", "rejected"]}
    assert events[1].note == "Blurry photos"


async def test_hide_restore_archive(
    client: AsyncClient, db_session: AsyncSession, provider: User, admin: User
) -> None:
    tour = await make_tour(db_session, provider, status=TourStatus.published, is_featured=True)
    mine, theirs = f"{MINE}/{tour.id}", f"{ADMIN}/{tour.id}"
    hp, ha = auth_headers(provider), auth_headers(admin)
    r = await client.post(f"{theirs}/hide", headers=ha)
    assert (r.json()["status"], r.json()["is_featured"]) == ("hidden", False)
    r = await client.post(f"{mine}/submit-review", headers=hp)  # can't undo moderation
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    r = await client.post(f"{theirs}/restore", headers=ha)
    assert r.json()["status"] == "unpublished"
    r = await client.post(f"{theirs}/archive", headers=ha)
    assert r.json()["status"] == "archived"
    assert (await client.post(f"{theirs}/archive", headers=ha)).status_code == 409


async def test_feature_only_published(
    client: AsyncClient, db_session: AsyncSession, provider: User, admin: User
) -> None:
    ha = auth_headers(admin)
    live = await make_tour(db_session, provider, status=TourStatus.published)
    draft = await make_tour(db_session, provider)
    for _ in range(2):  # repeating is harmless and is not audited twice
        r = await client.post(f"{ADMIN}/{live.id}/feature", headers=ha)
        assert (r.status_code, r.json()["is_featured"]) == (200, True)
    r = await client.post(f"{ADMIN}/{live.id}/unfeature", headers=ha)
    assert r.json()["is_featured"] is False
    assert [(e.action, e.changes) for e in await _events(db_session, live.id)] == [
        ("tour.featured", {"featured": [False, True]}),
        ("tour.unfeatured", {"featured": [True, False]}),
    ]
    r = await client.post(f"{ADMIN}/{draft.id}/feature", headers=ha)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "TOUR_NOT_PUBLISHED"


async def test_admin_list_and_detail(
    client: AsyncClient, db_session: AsyncSession, provider: User, admin: User
) -> None:
    ha = auth_headers(admin)
    waiting = await make_tour(db_session, provider, status=TourStatus.pending_review)
    other = await make_tour(db_session, await make_provider(db_session))
    listed = (await client.get(ADMIN, headers=ha)).json()["items"]
    assert [t["id"] for t in listed] == [str(other.id), str(waiting.id)]
    queue = (await client.get(ADMIN, headers=ha, params={"status": "pending_review"})).json()
    assert [t["id"] for t in queue["items"]] == [str(waiting.id)]
    assert provider.provider_profile is not None
    own = await client.get(
        ADMIN, headers=ha, params={"provider_id": str(provider.provider_profile.id)}
    )
    assert [t["id"] for t in own.json()["items"]] == [str(waiting.id)]
    detail = (await client.get(f"{ADMIN}/{waiting.id}", headers=ha)).json()
    assert detail["provider"]["business_name"] == "Test Tours Co"
    assert (await client.get(f"{ADMIN}/{uuid7()}", headers=ha)).status_code == 404
    assert (await client.post(f"{ADMIN}/{uuid7()}/approve", headers=ha)).status_code == 404


async def test_cannot_approve_for_a_suspended_provider(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    suspended = await make_provider(db_session, approval_status=ApprovalStatus.suspended)
    tour = await make_tour(db_session, suspended, status=TourStatus.pending_review)
    r = await client.post(f"{ADMIN}/{tour.id}/approve", headers=auth_headers(admin))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "PROVIDER_NOT_APPROVED"


async def test_suspending_a_provider_unpublishes_their_tours(
    client: AsyncClient, db_session: AsyncSession, provider: User, admin: User
) -> None:
    live = [
        await make_tour(db_session, provider, status=TourStatus.published, is_featured=True)
        for _ in range(2)
    ]
    waiting = await make_tour(db_session, provider, status=TourStatus.pending_review)
    unrelated = await make_tour(
        db_session,
        await make_provider(db_session),
        status=TourStatus.published,
        published_at=datetime.now(UTC),
    )
    assert provider.provider_profile is not None
    profile_id = provider.provider_profile.id
    ha = auth_headers(admin)
    r = await client.post(f"/api/v1/admin/providers/{profile_id}/suspend", headers=ha)
    assert r.status_code == 200
    by_id = {t["id"]: t for t in (await client.get(ADMIN, headers=ha)).json()["items"]}
    assert {by_id[str(t.id)]["status"] for t in live} == {"unpublished"}
    assert {by_id[str(t.id)]["is_featured"] for t in live} == {False}
    assert by_id[str(waiting.id)]["status"] == "pending_review"
    assert by_id[str(unrelated.id)]["status"] == "published"
    event = (await _events(db_session, profile_id))[-1]
    assert event.metadata_ is not None
    unpublished = event.metadata_.pop("unpublished_tour_ids")
    assert sorted(unpublished) == sorted(str(t.id) for t in live)
    assert event.metadata_ == {"rejected_booking_ids": []}
    assert event.changes == {"status": ["approved", "suspended"]}
