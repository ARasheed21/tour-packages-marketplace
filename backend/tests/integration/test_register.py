from typing import Any

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import AuditEvent
from app.modules.users.models import User

URL = "/api/v1/auth/register"


def traveler(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "account_type": "traveler",
        "name": "Sara Ali",
        "email": "sara@example.com",
        "password": "Passw0rd!",
    }
    body.update(overrides)
    return body


def provider(**overrides: Any) -> dict[str, Any]:
    body = traveler(account_type="provider", email="nile@example.com", business_name="Nile Tours")
    body.update(overrides)
    return body


async def _user_count(session: AsyncSession) -> int:
    return (await session.execute(select(func.count()).select_from(User))).scalar_one()


async def test_traveler_registers(client: AsyncClient) -> None:
    r = await client.post(URL, json=traveler())
    assert r.status_code == 201
    body = r.json()
    assert body["role"] == "traveler"
    assert body["status"] == "active"
    assert body["email"] == "sara@example.com"
    assert body["provider"] is None
    assert "password_hash" not in body and "password" not in body


async def test_email_is_stored_lowercase(client: AsyncClient) -> None:
    r = await client.post(URL, json=traveler(email="Sara@Example.COM"))
    assert r.status_code == 201
    assert r.json()["email"] == "sara@example.com"


async def test_provider_application_is_pending(client: AsyncClient) -> None:
    r = await client.post(URL, json=provider())
    assert r.status_code == 201
    body = r.json()
    assert body["role"] == "provider"
    assert body["provider"]["business_name"] == "Nile Tours"
    assert body["provider"]["approval_status"] == "pending"


async def test_duplicate_email_different_case_conflicts(client: AsyncClient) -> None:
    assert (await client.post(URL, json=traveler())).status_code == 201
    r = await client.post(URL, json=traveler(email="SARA@example.com"))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "EMAIL_ALREADY_REGISTERED"


async def test_role_field_is_rejected(client: AsyncClient, db_session: AsyncSession) -> None:
    r = await client.post(URL, json=traveler(role="admin"))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert await _user_count(db_session) == 0


async def test_status_and_approval_fields_are_rejected(client: AsyncClient) -> None:
    assert (await client.post(URL, json=traveler(status="active"))).status_code == 422
    assert (await client.post(URL, json=provider(approval_status="approved"))).status_code == 422


async def test_admin_account_type_is_rejected(client: AsyncClient) -> None:
    r = await client.post(URL, json=traveler(account_type="admin"))
    assert r.status_code == 422


async def test_password_length_bounds(client: AsyncClient) -> None:
    assert (await client.post(URL, json=traveler(password="x" * 7))).status_code == 422
    assert (await client.post(URL, json=traveler(password="x" * 129))).status_code == 422
    assert (await client.post(URL, json=traveler(password="x" * 128))).status_code == 201


async def test_blank_name_is_rejected(client: AsyncClient) -> None:
    assert (await client.post(URL, json=traveler(name="   "))).status_code == 422


async def test_invalid_email_is_rejected(client: AsyncClient) -> None:
    assert (await client.post(URL, json=traveler(email="not-an-email"))).status_code == 422


async def test_provider_without_business_name_is_rejected(client: AsyncClient) -> None:
    body = provider()
    del body["business_name"]
    r = await client.post(URL, json=body)
    assert r.status_code == 422
    assert "business_name" in r.json()["error"]["details"][0]["field"]


async def test_registration_is_audited(client: AsyncClient, db_session: AsyncSession) -> None:
    ids = [(await client.post(URL, json=body)).json()["id"] for body in (traveler(), provider())]
    assert (await client.post(URL, json=traveler())).status_code == 409  # leaves no entry
    events = (await db_session.scalars(select(AuditEvent).order_by(AuditEvent.id))).all()
    assert [(e.action, str(e.actor_id), str(e.entity_id)) for e in events] == [
        ("user.registered", i, i) for i in ids
    ]
    assert [e.metadata_ for e in events] == [{"role": "traveler"}, {"role": "provider"}]
    assert [e.changes for e in events] == [None, None]  # no name, email or phone
