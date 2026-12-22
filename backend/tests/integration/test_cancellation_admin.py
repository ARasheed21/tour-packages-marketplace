"""Admins write the policies. Their rules never change, and exactly one is the default."""

import asyncio
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.core.errors import AppError
from app.modules.audit.models import AuditEvent
from app.modules.cancellation.models import CancellationPolicy
from app.modules.cancellation.schemas import CancellationPolicyUpdate
from app.modules.cancellation.service import CancellationPolicyService, default_policy
from app.modules.users.models import User, UserRole
from tests.factories import make_user
from tests.helpers import auth_headers

URL = "/api/v1/admin/cancellation-policies"
WEEKLY = {
    "name": "Weekly",
    "description": "Free until a week before the start.",
    "rules": [
        {"min_hours_before": 0, "penalty_percent": 100},
        {"min_hours_before": 168, "penalty_percent": 0},
    ],
}


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


async def _events(session: AsyncSession, action: str) -> list[AuditEvent]:
    stmt = select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)
    return list(await session.scalars(stmt))


async def test_the_starting_policies(client: AsyncClient, admin: User) -> None:
    r = await client.get(URL, headers=auth_headers(admin))
    assert r.status_code == 200, r.text
    seen = [
        (
            p["name"],
            p["is_default"],
            p["is_active"],
            [(rule["min_hours_before"], rule["penalty_percent"]) for rule in p["rules"]],
        )
        for p in r.json()
    ]
    assert seen == [
        ("Flexible", True, True, [(24, 0), (0, 100)]),
        ("Moderate", False, True, [(168, 0), (24, 50), (0, 100)]),
        ("Strict", False, True, [(336, 0), (168, 50), (0, 100)]),
    ]


async def test_create_a_policy(client: AsyncClient, db_session: AsyncSession, admin: User) -> None:
    r = await client.post(URL, headers=auth_headers(admin), json=WEEKLY)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["is_active"], body["is_default"]) == (True, False)
    assert [rule["min_hours_before"] for rule in body["rules"]] == [168, 0]  # most hours first
    listed = (await client.get(URL, headers=auth_headers(admin))).json()
    assert body in listed
    (event,) = await _events(db_session, "cancellation_policy.created")
    assert (str(event.entity_id), event.actor_id) == (body["id"], admin.id)
    assert event.metadata_ == {"name": "Weekly", "rules": ["168 h: 0%", "0 h: 100%"]}


@pytest.mark.parametrize(
    "rules",
    [
        [],
        [(h, 100) for h in range(6)],
        [(24, 0)],
        [(24, 0), (24, 50), (0, 100)],
        [(24, 50), (0, 20)],
        [(2161, 0), (0, 100)],
        [(24, 0), (0, 101)],
        [(24, -1), (0, 100)],
    ],
)
async def test_rules_that_make_no_sense_are_refused(
    client: AsyncClient, admin: User, rules: list[tuple[int, int]]
) -> None:
    sent = [{"min_hours_before": h, "penalty_percent": p} for h, p in rules]
    r = await client.post(URL, headers=auth_headers(admin), json=WEEKLY | {"rules": sent})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR"), r.text
    assert all(d["field"].startswith("rules") for d in r.json()["error"]["details"])


async def test_a_name_is_used_once(client: AsyncClient, admin: User) -> None:
    h = auth_headers(admin)
    r = await client.post(URL, headers=h, json=WEEKLY | {"name": " flexible "})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "NAME_TAKEN")
    made = (await client.post(URL, headers=h, json=WEEKLY)).json()
    r = await client.patch(f"{URL}/{made['id']}", headers=h, json={"name": "STRICT"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "NAME_TAKEN")
    r = await client.patch(f"{URL}/{made['id']}", headers=h, json={"name": "WEEKLY"})
    assert (r.status_code, r.json()["name"]) == (200, "WEEKLY")  # its own name, corrected


async def test_the_text_can_be_corrected_and_the_rules_cannot(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    h = auth_headers(admin)
    made = (await client.post(URL, headers=h, json=WEEKLY)).json()
    one = f"{URL}/{made['id']}"
    r = await client.patch(one, headers=h, json={"rules": WEEKLY["rules"]})
    assert r.status_code == 422
    r = await client.patch(one, headers=h, json={"description": "Free for a long time."})
    assert r.status_code == 200, r.text
    assert r.json() == made | {"description": "Free for a long time."}
    (event,) = await _events(db_session, "cancellation_policy.updated")
    assert event.changes == {"description": [WEEKLY["description"], "Free for a long time."]}
    # Saving the same again is not a change.
    await client.patch(one, headers=h, json={"description": "Free for a long time."})
    assert len(await _events(db_session, "cancellation_policy.updated")) == 1
    r = await client.patch(f"{URL}/{uuid7()}", headers=h, json={"name": "X"})
    assert r.status_code == 404


async def test_the_default_moves_and_can_never_be_off(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    h = auth_headers(admin)
    flexible, moderate, _ = (await client.get(URL, headers=h)).json()

    async def patch(policy: dict[str, Any], **body: Any) -> tuple[int, Any]:
        r = await client.patch(f"{URL}/{policy['id']}", headers=h, json=body)
        return r.status_code, r.json().get("error", {}).get("code")

    refused = (409, "CANCELLATION_POLICY_INACTIVE")
    assert await patch(flexible, is_active=False) == refused
    assert await patch(flexible, is_default=False) == (422, "VALIDATION_ERROR")
    assert await patch(moderate, is_active=False) == (200, None)
    assert await patch(moderate, is_default=True) == refused
    assert await patch(moderate, is_active=False, is_default=True) == refused
    assert await patch(moderate, is_active=True, is_default=True) == (200, None)
    assert await patch(moderate, is_default=True) == (200, None)
    listed = (await client.get(URL, headers=h)).json()
    assert [(p["name"], p["is_default"]) for p in listed][:2] == [
        ("Moderate", True),
        ("Flexible", False),
    ]
    assert (await default_policy(db_session)).name == "Moderate"
    assert await patch(flexible, is_active=False) == (200, None)
    changes = [e.changes for e in await _events(db_session, "cancellation_policy.updated")]
    assert changes == [
        {"is_active": [True, False]},
        {"is_default": [True, False]},  # the old default says so too
        {"is_active": [False, True], "is_default": [False, True]},
        {"is_active": [True, False]},
    ]


async def test_two_admins_change_the_default_at_once(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        policies = {p.name: p.id for p in await s.scalars(select(CancellationPolicy))}
        await s.commit()

    async def change(name: str, **body: Any) -> str:
        async with sessions() as s:
            try:
                await CancellationPolicyService(s).update(
                    policies[name], CancellationPolicyUpdate(**body), admin
                )
                return "ok"
            except AppError as exc:
                return exc.code

    for _ in range(8):
        results = await asyncio.gather(
            change("Moderate", is_default=True),
            change("Strict", is_default=True),
            change("Moderate", is_active=False),
        )
        assert results[1] == "ok" and set(results) <= {"ok", "CANCELLATION_POLICY_INACTIVE"}
        async with sessions() as s:
            default = await default_policy(s)  # exactly one, or this fails
            assert default.is_active and default.name in ("Moderate", "Strict")
        assert await change("Flexible", is_default=True) == "ok"
        assert await change("Moderate", is_active=True) == "ok"
