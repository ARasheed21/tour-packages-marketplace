import re
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.modules.catalog.models import CatalogStatus
from app.modules.tours.models import TourStatus
from app.modules.users.models import ApprovalStatus, User
from tests.factories import make_catalog, make_provider, make_tour
from tests.helpers import auth_headers

URL = "/api/v1/provider/tours"


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


async def test_create_draft_with_only_a_title(client: AsyncClient, provider: User) -> None:
    r = await client.post(URL, headers=auth_headers(provider), json={"title": "Luxor Day Tour"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "draft"
    assert re.fullmatch(r"luxor-day-tour-[0-9a-f]{6}", body["slug"])
    assert body["currency"] == "USD"
    assert body["price_per_person"] is None
    assert body["included_items"] == []
    assert body["images"] == []


async def test_create_full_tour(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    category, destination = await make_catalog(db_session)
    r = await client.post(
        URL,
        headers=auth_headers(provider),
        json={
            "title": "Nile Cruise",
            "short_description": "Three nights on the Nile",
            "description": "Aswan to Luxor.",
            "category_id": str(category.id),
            "destination_id": str(destination.id),
            "duration_days": 4,
            "price_per_person": "349.9",
            "max_group_size": 20,
            "meeting_point": "Aswan dock",
            "included_items": ["Meals", "Guide"],
            "excluded_items": ["Flights"],
            "cancellation_policy": "Free up to 24h before.",
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["price_per_person"] == "349.90"
    assert body["category"]["slug"] == category.slug
    assert body["destination"]["country_code"] == "EG"
    assert body["included_items"] == ["Meals", "Guide"]


async def test_price_with_endless_zeros(client: AsyncClient, provider: User) -> None:
    body = {"title": "T", "price_per_person": "5." + "0" * 20_000}
    r = await client.post(URL, headers=auth_headers(provider), json=body)
    assert r.status_code in (201, 422), r.text


async def test_non_ascii_title_gets_a_fallback_slug(client: AsyncClient, provider: User) -> None:
    r = await client.post(URL, headers=auth_headers(provider), json={"title": "رحلة الأقصر"})
    assert r.status_code == 201
    assert re.fullmatch(r"tour-[0-9a-f]{6}", r.json()["slug"])


async def test_very_long_title_keeps_slug_within_limit(client: AsyncClient, provider: User) -> None:
    r = await client.post(URL, headers=auth_headers(provider), json={"title": "a" * 160})
    assert r.status_code == 201
    assert len(r.json()["slug"]) <= 80


@pytest.mark.parametrize(
    "extra",
    [
        {"status": "published"},
        {"provider_id": str(uuid7())},
        {"is_featured": True},
        {"average_rating": 5},
        {"currency": "EUR"},
        {"price_per_person": 0},
        {"price_per_person": -1},
        {"price_per_person": "10.999"},
        {"price_per_person": "NaN"},
        {"duration_days": 0},
        {"max_group_size": 0},
        {"title": "   "},
        {"title": "bad\u0000title"},
        {"included_items": ["ok", "bad\u0000item"]},
    ],
)
async def test_invalid_create_bodies(
    client: AsyncClient, provider: User, extra: dict[str, Any]
) -> None:
    r = await client.post(URL, headers=auth_headers(provider), json={"title": "T", **extra})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_unknown_or_inactive_catalog_items(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    category, destination = await make_catalog(db_session)
    category.status = CatalogStatus.inactive
    await db_session.flush()
    h = auth_headers(provider)
    for category_id in (uuid7(), category.id):
        r = await client.post(URL, headers=h, json={"title": "T", "category_id": str(category_id)})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "INVALID_CATEGORY"
    r = await client.post(URL, headers=h, json={"title": "T", "destination_id": str(uuid7())})
    assert r.json()["error"]["code"] == "INVALID_DESTINATION"


async def test_list_is_own_tours_only_filtered_and_paged(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    other = await make_provider(db_session)
    await make_tour(db_session, other)
    mine = [await make_tour(db_session, provider) for _ in range(3)]
    live = await make_tour(db_session, provider, status=TourStatus.published)
    h = auth_headers(provider)

    first = (await client.get(URL, headers=h, params={"limit": 3})).json()
    second = (
        await client.get(
            URL, headers=h, params={"limit": 3, "cursor": first["page"]["next_cursor"]}
        )
    ).json()
    ids = [t["id"] for t in first["items"] + second["items"]]
    assert ids == [str(t.id) for t in [live, *reversed(mine)]]
    assert second["page"]["next_cursor"] is None

    filtered = (await client.get(URL, headers=h, params={"status": "published"})).json()
    assert [t["id"] for t in filtered["items"]] == [str(live.id)]


async def test_foreign_tour_is_404(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, await make_provider(db_session))
    h = auth_headers(provider)
    assert (await client.get(f"{URL}/{tour.id}", headers=h)).status_code == 404
    assert (
        await client.patch(f"{URL}/{tour.id}", headers=h, json={"title": "X"})
    ).status_code == 404
    assert (await client.delete(f"{URL}/{tour.id}", headers=h)).status_code == 404


async def test_patch_draft(client: AsyncClient, db_session: AsyncSession, provider: User) -> None:
    tour = await make_tour(db_session, provider)
    r = await client.patch(
        f"{URL}/{tour.id}",
        headers=auth_headers(provider),
        json={"title": "Aswan Trip", "price_per_person": 75, "meeting_point": None},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["title"] == "Aswan Trip"
    assert re.fullmatch(r"aswan-trip-[0-9a-f]{6}", body["slug"])
    assert body["price_per_person"] == "75.00"
    assert body["meeting_point"] is None


async def test_patch_category_is_reflected_in_response(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider)
    category, _ = await make_catalog(db_session)
    r = await client.patch(
        f"{URL}/{tour.id}", headers=auth_headers(provider), json={"category_id": str(category.id)}
    )
    assert r.json()["category"]["id"] == str(category.id)


async def test_slug_is_frozen_after_first_publication(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    from datetime import UTC, datetime

    tour = await make_tour(
        db_session, provider, status=TourStatus.unpublished, published_at=datetime.now(UTC)
    )
    slug = tour.slug
    r = await client.patch(
        f"{URL}/{tour.id}", headers=auth_headers(provider), json={"title": "New Name"}
    )
    assert r.json()["title"] == "New Name"
    assert r.json()["slug"] == slug


@pytest.mark.parametrize("status", list(TourStatus))
async def test_editable_and_deletable_states(
    client: AsyncClient, db_session: AsyncSession, provider: User, status: TourStatus
) -> None:
    tour = await make_tour(db_session, provider, status=status, published_at=_now_if(status))
    h = auth_headers(provider)
    editable = status in (TourStatus.draft, TourStatus.rejected, TourStatus.unpublished)
    r = await client.patch(f"{URL}/{tour.id}", headers=h, json={"duration_days": 2})
    assert r.status_code == (200 if editable else 409)
    if not editable:
        assert r.json()["error"]["code"] == "TOUR_NOT_EDITABLE"
    deleted = await client.delete(f"{URL}/{tour.id}", headers=h)
    if status is TourStatus.draft:
        assert deleted.status_code == 204
        assert (await client.get(f"{URL}/{tour.id}", headers=h)).status_code == 404
    else:
        assert deleted.status_code == 409


def _now_if(status: TourStatus) -> Any:
    from datetime import UTC, datetime

    return datetime.now(UTC) if status is TourStatus.published else None


async def test_unapproved_providers_cannot_create(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    pending = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    r = await client.post(URL, headers=auth_headers(pending), json={"title": "T"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "PROVIDER_NOT_APPROVED"

    suspended = await make_provider(db_session, approval_status=ApprovalStatus.suspended)
    await make_tour(db_session, suspended)
    h = auth_headers(suspended)
    assert len((await client.get(URL, headers=h)).json()["items"]) == 1
    assert (await client.post(URL, headers=h, json={"title": "T"})).status_code == 403
