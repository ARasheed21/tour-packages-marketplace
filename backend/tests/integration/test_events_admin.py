"""Admins see the outbox and can retry a dead event (spec D§10)."""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.contracts.events import Recipient, TourApprovedData
from app.core.clock import utc_now
from app.core.outbox import OutboxEvent, OutboxStatus, publish
from app.modules.audit.models import AuditEvent
from app.modules.users.models import User, UserRole
from tests.factories import make_user
from tests.helpers import auth_headers

URL = "/api/v1/admin/events"
EMAIL = "secret-person@example.com"


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


async def _add(
    session: AsyncSession,
    *,
    status: OutboxStatus,
    type_: str = "TourApproved",
    actor_id: UUID | None = None,
    attempts: int = 0,
    last_error: str | None = None,
) -> OutboxEvent:
    row = OutboxEvent(
        id=uuid7(),
        type=type_,
        version=1,
        payload={"actor_id": str(actor_id) if actor_id else None, "data": {"email": EMAIL}},
        status=status,
        attempts=attempts,
        last_error=last_error,
        available_at=utc_now() + timedelta(hours=3),
    )
    if status is OutboxStatus.processed:
        row.processed_at = utc_now()
    session.add(row)
    await session.flush()
    return row


async def test_the_default_filter_is_dead_and_the_payload_is_never_shown(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    actor = uuid4()
    dead = await _add(
        db_session, status=OutboxStatus.dead, actor_id=actor, attempts=5, last_error="KeyError"
    )
    await _add(db_session, status=OutboxStatus.pending)
    await _add(db_session, status=OutboxStatus.processed)

    r = await client.get(URL, headers=auth_headers(admin))

    assert r.status_code == 200
    body = r.json()
    [item] = body["items"]
    assert item["id"] == str(dead.id)
    assert (item["type"], item["version"], item["status"]) == ("TourApproved", 1, "dead")
    assert (item["attempts"], item["last_error"]) == (5, "KeyError")
    assert item["actor_id"] == str(actor)
    assert item["created_at"] and item["processed_at"] is None
    assert set(item) == {
        "id",
        "type",
        "version",
        "status",
        "attempts",
        "last_error",
        "created_at",
        "processed_at",
        "actor_id",
    }
    assert EMAIL not in r.text
    assert body["page"]["total"] == 1


async def test_filters_by_status_and_type_and_pages_newest_first(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    h = auth_headers(admin)
    processed = [await _add(db_session, status=OutboxStatus.processed) for _ in range(3)]
    other = await _add(db_session, status=OutboxStatus.processed, type_="BookingCreated")
    await _add(db_session, status=OutboxStatus.pending)

    r = await client.get(URL, params={"status": "processed", "limit": 2}, headers=h)
    page = r.json()
    assert [i["id"] for i in page["items"]] == [str(other.id), str(processed[2].id)]
    assert page["page"]["total"] == 4
    assert page["page"]["next_cursor"]

    r = await client.get(
        URL,
        params={"status": "processed", "limit": 2, "cursor": page["page"]["next_cursor"]},
        headers=h,
    )
    assert [i["id"] for i in r.json()["items"]] == [str(processed[1].id), str(processed[0].id)]
    assert r.json()["page"]["next_cursor"] is None

    r = await client.get(URL, params={"status": "processed", "type": "BookingCreated"}, headers=h)
    assert [i["id"] for i in r.json()["items"]] == [str(other.id)]
    assert r.json()["page"]["total"] == 1

    r = await client.get(URL, params={"status": "pending"}, headers=h)
    assert r.json()["page"]["total"] == 1


async def test_an_unknown_status_is_rejected(client: AsyncClient, admin: User) -> None:
    r = await client.get(URL, params={"status": "nope"}, headers=auth_headers(admin))
    assert r.status_code == 422


async def test_retry_puts_a_dead_event_back_in_the_queue_and_wakes_the_worker(
    client: AsyncClient, app: FastAPI, db_session: AsyncSession, admin: User
) -> None:
    dead = await _add(db_session, status=OutboxStatus.dead, attempts=5, last_error="KeyError")
    wakeup = app.state.notification_wakeup
    wakeup.clear()
    before = utc_now()

    r = await client.post(f"{URL}/{dead.id}/retry", headers=auth_headers(admin))

    assert r.status_code == 200
    body: dict[str, Any] = r.json()
    assert (body["id"], body["status"], body["attempts"], body["last_error"]) == (
        str(dead.id),
        "pending",
        0,
        None,
    )
    row = (
        await db_session.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.id == dead.id)
            .execution_options(populate_existing=True)
        )
    ).one()
    assert row.status is OutboxStatus.pending and row.attempts == 0 and row.last_error is None
    assert before <= row.available_at <= utc_now()
    [audit] = (
        await db_session.scalars(select(AuditEvent).where(AuditEvent.action == "event.retried"))
    ).all()
    assert (audit.actor_id, audit.entity_type, audit.entity_id) == (admin.id, "event", dead.id)
    assert EMAIL not in str(audit.metadata_)
    assert wakeup.is_set()


async def test_the_retried_event_is_relayed(
    client: AsyncClient, db_session: AsyncSession, admin: User, drain: Any
) -> None:
    dead = await _add(db_session, status=OutboxStatus.dead, attempts=5)
    dead.payload = _envelope(dead.id)
    await db_session.flush()
    await client.post(f"{URL}/{dead.id}/retry", headers=auth_headers(admin))

    assert (await drain())["outbox"] == 1


def _envelope(event_id: UUID) -> dict[str, Any]:
    from app.contracts.events import Envelope

    data = TourApprovedData(
        tour_id=uuid4(),
        tour_title="Alps",
        provider=Recipient(user_id=uuid4(), email=EMAIL, name="P"),
    )
    return Envelope(
        id=event_id,
        type="TourApproved",
        occurred_at=utc_now(),
        actor_id=None,
        correlation_id=None,
        dedupe_key=None,
        data=data.model_dump(mode="json"),
    ).model_dump(mode="json")


@pytest.mark.parametrize("status", [OutboxStatus.pending, OutboxStatus.processed])
async def test_only_a_dead_event_can_be_retried(
    client: AsyncClient, db_session: AsyncSession, admin: User, status: OutboxStatus
) -> None:
    row = await _add(db_session, status=status)

    r = await client.post(f"{URL}/{row.id}/retry", headers=auth_headers(admin))

    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    assert (
        await db_session.scalar(select(AuditEvent).where(AuditEvent.action == "event.retried"))
    ) is None


async def test_retrying_an_unknown_event_is_404(client: AsyncClient, admin: User) -> None:
    r = await client.post(f"{URL}/{uuid4()}/retry", headers=auth_headers(admin))
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


async def test_a_published_event_shows_up_pending(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    event_id = await publish(
        db_session,
        TourApprovedData(
            tour_id=uuid4(),
            tour_title="Alps",
            provider=Recipient(user_id=uuid4(), email=EMAIL, name="P"),
        ),
        actor_id=admin.id,
    )
    r = await client.get(URL, params={"status": "pending"}, headers=auth_headers(admin))
    [item] = r.json()["items"]
    assert (item["id"], item["actor_id"]) == (str(event_id), str(admin.id))
