import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import ApprovedProvider
from app.modules.audit.models import AuditEvent
from app.modules.users.models import ApprovalStatus
from tests.factories import make_provider, make_user
from tests.helpers import auth_headers

URL = "/api/v1/provider/profile"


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
            "logo_url": "https://cdn.example.com/logo.png",
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["business_name"] == "Red Sea Divers"
    assert body["location"] == "Hurghada"
    assert body["logo_url"] == "https://cdn.example.com/logo.png"


async def test_patch_cannot_set_approval_status(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    r = await client.patch(
        URL, headers=auth_headers(provider), json={"approval_status": "approved"}
    )
    assert r.status_code == 422


async def test_patch_rejects_insecure_logo_url(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = await make_provider(db_session)
    r = await client.patch(
        URL, headers=auth_headers(provider), json={"logo_url": "http://x.com/a.png"}
    )
    assert r.status_code == 422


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
    assert event.metadata_ == {"from": "rejected", "to": "pending"}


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
