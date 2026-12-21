"""The block list from the admin's side (GW§6.4)."""

from datetime import timedelta

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.integrations.gateway import SqlBlockListSource, cleanup_gateway_tables
from app.modules.audit.models import AuditEvent
from app.modules.gateway_admin.models import GatewayBlock
from app.modules.users.models import User, UserRole
from tests.factories import make_user
from tests.helpers import auth_headers

URL = "/api/v1/admin/blocks"


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


async def test_admins_add_list_and_remove_blocks(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    h = auth_headers(admin)
    r = await client.post(URL, headers=h, json={"network": "203.0.113.9", "reason": "Scraping"})
    assert r.status_code == 201, r.text
    block = r.json()
    assert (block["network"], block["created_by"]) == ("203.0.113.9/32", str(admin.id))
    listed = (await client.get(URL, headers=h)).json()["items"]
    assert [b["id"] for b in listed] == [block["id"]]
    assert (await client.delete(f"{URL}/{block['id']}", headers=h)).status_code == 204
    assert (await client.get(URL, headers=h)).json()["items"] == []
    actions = (await db_session.scalars(select(AuditEvent.action).order_by(AuditEvent.seq))).all()
    assert actions[-2:] == ["gateway.block_added", "gateway.block_removed"]


@pytest.mark.parametrize(
    ("network", "code"),
    [
        ("0.0.0.0/0", "BLOCK_TOO_WIDE"),
        ("::/0", "BLOCK_TOO_WIDE"),
        ("127.0.0.0/8", "BLOCK_OWN_ADDRESS"),
    ],
)
async def test_blocks_that_would_lock_out_are_refused(
    client: AsyncClient, admin: User, network: str, code: str
) -> None:
    r = await client.post(
        URL, headers=auth_headers(admin), json={"network": network, "reason": "x"}
    )
    assert (r.status_code, r.json()["error"]["code"]) == (422, code)


async def test_one_entry_per_network(client: AsyncClient, admin: User) -> None:
    h = auth_headers(admin)
    body = {"network": "198.51.100.0/24", "reason": "x"}
    assert (await client.post(URL, headers=h, json=body)).status_code == 201
    r = await client.post(URL, headers=h, json=body | {"network": "198.51.100.7/24"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "BLOCK_EXISTS")


async def test_a_blocked_address_is_refused(
    app: FastAPI, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as s:
        s.add(GatewayBlock(network="198.51.100.0/24", reason="x"))
        await s.commit()
    transport = ASGITransport(app=app, client=("198.51.100.20", 1))
    async with AsyncClient(transport=transport, base_url="http://test") as stranger:
        r = await stranger.get("/api/v1/tours")
        assert (r.status_code, r.json()["error"]["code"]) == (403, "BLOCKED")
        assert (await stranger.get("/health")).status_code == 200


async def test_automatic_blocks_expire_and_are_cleaned_up(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    source = SqlBlockListSource(sessions)
    await source.add_temporary("192.0.2.7/32", "auto", utc_now() + timedelta(hours=1))
    await source.add_temporary("192.0.2.8/32", "auto", utc_now() - timedelta(seconds=1))
    assert list(await source.networks()) == ["192.0.2.7/32"]
    async with sessions() as s:
        system = (
            await s.scalars(select(AuditEvent).where(AuditEvent.action == "gateway.block_added"))
        ).all()
    assert {e.actor_type for e in system} == {"system"}
    assert await cleanup_gateway_tables(sessions) == {"gateway_blocks_expired": 1}
    async with sessions() as s:
        assert [str(n) for n in (await s.scalars(select(GatewayBlock.network))).all()] == [
            "192.0.2.7/32"
        ]
