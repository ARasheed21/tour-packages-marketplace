import uuid

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import ApprovedProvider
from app.modules.audit.models import AuditEvent
from app.modules.media.models import Media
from app.modules.tours.models import TourStatus
from app.modules.users.models import ApprovalStatus, User, UserRole
from tests.conftest import Drain
from tests.factories import make_media, make_provider, make_tour, make_user
from tests.helpers import auth_headers, ready_photo

URL = "/api/v1/provider/profile"


async def _logo(client: AsyncClient, session: AsyncSession, provider: User) -> str | None:
    """The logo as the provider sees it. Reads the row again, as a request of its own does."""
    await session.commit()
    await session.refresh(provider)
    await session.refresh(provider.provider_profile)
    r = await client.get(URL, headers=auth_headers(provider))
    assert r.status_code == 200, r.text
    logo: str | None = r.json()["logo_url"]
    return logo


async def _state(session: AsyncSession, media_id: str) -> tuple[str, str | None]:
    stmt = select(Media.status, Media.attached_type).where(Media.id == uuid.UUID(media_id))
    status, attached_type = (await session.execute(stmt)).one()
    return status, attached_type


async def test_provider_reads_own_profile(client: AsyncClient, db_session: AsyncSession) -> None:
    provider = await make_provider(db_session, business_name="Nile Tours")
    r = await client.get(URL, headers=auth_headers(provider))
    assert r.status_code == 200
    assert r.json()["business_name"] == "Nile Tours"
    assert r.json()["approval_status"] == "approved"


async def test_traveler_cannot_read_provider_profile(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    traveler = await make_user(db_session)
    assert (await client.get(URL, headers=auth_headers(traveler))).status_code == 403


async def test_patch_updates_fields(client: AsyncClient, db_session: AsyncSession) -> None:
    provider = await make_provider(db_session)
    r = await client.patch(
        URL,
        headers=auth_headers(provider),
        json={
            "business_name": "Red Sea Divers",
            "location": "Hurghada",
            "contact_email": "Hello@RedSea.example",
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["business_name"] == "Red Sea Divers"
    assert body["location"] == "Hurghada"
    assert body["logo_url"] is None


async def test_patch_cannot_set_approval_status(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    r = await client.patch(
        URL, headers=auth_headers(provider), json={"approval_status": "approved"}
    )
    assert r.status_code == 422


async def test_an_address_on_another_website_cannot_be_the_logo(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = await make_provider(db_session)
    r = await client.patch(
        URL, headers=auth_headers(provider), json={"logo_url": "https://x.example/a.png"}
    )
    assert r.status_code == 422
    # One from before logos were uploaded is not shown any more, not to travelers either.
    assert provider.provider_profile is not None
    provider.provider_profile.old_logo_url = "https://x.example/a.png"
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    assert await _logo(client, db_session, provider) is None
    page = await client.get(f"/api/v1/tours/{tour.id}")
    assert page.json()["provider"]["logo_url"] is None


async def test_an_uploaded_logo_is_shown_replaced_and_removed(
    client: AsyncClient, db_session: AsyncSession, drain: Drain
) -> None:
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    headers = auth_headers(provider)

    first = await ready_photo(client, provider, drain, purpose="provider_logo")
    r = await client.patch(URL, headers=headers, json={"logo_media_id": first})
    assert r.status_code == 200, r.text
    logo = r.json()["logo_url"]
    assert first in logo and "/thumb-" in logo
    page = await client.get(f"/api/v1/tours/{tour.id}")
    assert page.json()["provider"]["logo_url"] == logo
    admin = auth_headers(await make_user(db_session, role=UserRole.admin))
    seen = await client.get("/api/v1/admin/providers", headers=admin)
    assert [p["logo_url"] for p in seen.json()["items"]] == [logo]

    # The same one again changes nothing, and other fields leave it alone.
    again = {"logo_media_id": first, "location": "Luxor"}
    r = await client.patch(URL, headers=headers, json=again)
    assert r.json()["logo_url"] == logo

    second = await ready_photo(client, provider, drain, purpose="provider_logo")
    r = await client.patch(URL, headers=headers, json={"logo_media_id": second})
    assert second in r.json()["logo_url"]
    assert await _state(db_session, first) == ("deleted", None)
    assert await _state(db_session, second) == ("ready", "provider")

    r = await client.patch(URL, headers=headers, json={"logo_media_id": None})
    assert r.json()["logo_url"] is None
    assert await _state(db_session, second) == ("deleted", None)
    events = await db_session.execute(
        select(AuditEvent.changes)
        .where(AuditEvent.action == "provider.profile_updated")
        .order_by(AuditEvent.id)
    )
    assert [list(changes or {}) for changes in events.scalars()] == [
        ["logo_media_id"],
        ["location"],
        ["logo_media_id"],
        ["logo_media_id"],
    ]


async def test_only_a_ready_logo_of_your_own_can_be_used(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = await make_provider(db_session)
    other = await make_provider(db_session)
    mine = await make_media(db_session, provider, purpose="provider_logo")
    assert provider.provider_profile is not None
    headers = auth_headers(provider)
    assert (
        await client.patch(URL, headers=headers, json={"logo_media_id": str(mine.id)})
    ).status_code == 200
    refused = {
        "NOT_FOUND": await make_media(db_session, other, purpose="provider_logo"),
        "MEDIA_WRONG_PURPOSE": await make_media(db_session, provider, purpose="tour_photo"),
        "MEDIA_NOT_READY": await make_media(
            db_session, provider, purpose="provider_logo", status="processing"
        ),
    }
    ids = {code: str(media.id) for code, media in refused.items()}
    await db_session.commit()
    for code, media_id in ids.items():
        r = await client.patch(URL, headers=headers, json={"logo_media_id": media_id})
        assert r.json()["error"]["code"] == code
        # The logo of before stays.
        assert await _logo(client, db_session, provider)


async def test_an_admin_can_remove_a_logo(client: AsyncClient, db_session: AsyncSession) -> None:
    provider = await make_provider(db_session)
    logo = await make_media(db_session, provider, purpose="provider_logo")
    headers = auth_headers(provider)
    await client.patch(URL, headers=headers, json={"logo_media_id": str(logo.id)})
    admin = auth_headers(await make_user(db_session, role=UserRole.admin))
    r = await client.request(
        "DELETE",
        f"/api/v1/admin/media/{logo.id}",
        headers=admin,
        json={"reason_code": "inappropriate"},
    )
    assert r.status_code < 300, r.text
    assert await _logo(client, db_session, provider) is None
    assert await _state(db_session, str(logo.id)) == ("deleted", None)


async def test_suspended_provider_cannot_edit(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = await make_provider(db_session, approval_status=ApprovalStatus.suspended)
    assert (await client.get(URL, headers=auth_headers(provider))).status_code == 200
    r = await client.patch(URL, headers=auth_headers(provider), json={"location": "Cairo"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "PROVIDER_SUSPENDED"


async def test_resubmit_after_rejection(client: AsyncClient, db_session: AsyncSession) -> None:
    provider = await make_provider(db_session, approval_status=ApprovalStatus.rejected)
    assert provider.provider_profile is not None
    provider.provider_profile.rejection_reason = "Missing license"
    await db_session.flush()
    r = await client.post(f"{URL}/resubmit", headers=auth_headers(provider))
    assert r.status_code == 200
    assert r.json()["approval_status"] == "pending"
    assert r.json()["rejection_reason"] is None
    event = (
        await db_session.execute(
            select(AuditEvent).where(AuditEvent.action == "provider.resubmitted")
        )
    ).scalar_one()
    assert event.actor_id == provider.id
    assert event.changes == {"status": ["rejected", "pending"]}


@pytest.mark.parametrize("status", [ApprovalStatus.pending, ApprovalStatus.approved])
async def test_resubmit_invalid_states(
    client: AsyncClient, db_session: AsyncSession, status: ApprovalStatus
) -> None:
    provider = await make_provider(db_session, approval_status=status)
    r = await client.post(f"{URL}/resubmit", headers=auth_headers(provider))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"


@pytest.fixture
def app_with_approved_route(app: FastAPI) -> FastAPI:
    @app.get("/_test/approved-only")
    async def approved_only(user: ApprovedProvider) -> dict[str, str]:
        return {"id": str(user.id)}

    return app


async def test_approved_provider_guard(
    client: AsyncClient, db_session: AsyncSession, app_with_approved_route: FastAPI
) -> None:
    approved = await make_provider(db_session)
    pending = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    assert (
        await client.get("/_test/approved-only", headers=auth_headers(approved))
    ).status_code == 200
    r = await client.get("/_test/approved-only", headers=auth_headers(pending))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "PROVIDER_NOT_APPROVED"
