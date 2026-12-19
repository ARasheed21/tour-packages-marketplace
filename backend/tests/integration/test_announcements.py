"""One message from an admin to everyone in an audience, in the inbox only (spec D§8.5)."""

from collections import Counter
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.contracts.notifications import Channel
from app.core.clock import utc_now
from app.core.outbox import OutboxEvent, OutboxStatus
from app.core.rate_limit import RateLimiter
from app.modules.announcements.models import Announcement
from app.modules.audit.models import AuditEvent
from app.modules.notifications.models import Notification, NotificationDelivery
from app.modules.notifications.service import NotificationService
from app.modules.users.models import User, UserRole, UserStatus
from tests.conftest import Drain
from tests.factories import make_provider, make_user
from tests.helpers import auth_headers

URL = "/api/v1/admin/announcements"
NEWS = {"title": "New season", "body": "Summer tours are open.\n\nSee {{ you }} soon!"}


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


async def _send(client: AsyncClient, admin: User, audience: str = "all", **changes: Any) -> Any:
    body = NEWS | {"audience": audience} | changes
    return await client.post(URL, headers=auth_headers(admin), json=body)


async def _recipients(session: AsyncSession) -> list[str]:
    return list(await session.scalars(select(Notification.recipient_id)))


async def test_it_is_saved_published_and_audited(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    r = await _send(client, admin, "travelers")
    assert r.status_code == 202, r.text
    assert set(r.json()) == {"id"}
    saved = await db_session.scalar(select(Announcement))
    assert saved is not None
    assert (str(saved.id), saved.title, saved.audience) == (
        r.json()["id"],
        "New season",
        "travelers",
    )
    assert saved.created_by == admin.id
    event = await db_session.scalar(select(OutboxEvent))
    assert event is not None and event.type == "AnnouncementPublished"
    assert event.payload["data"]["announcement_id"] == r.json()["id"]
    audit = await db_session.scalar(select(AuditEvent))
    assert audit is not None
    assert (audit.action, audit.entity_id, audit.actor_id) == (
        "announcement.published",
        saved.id,
        admin.id,
    )
    assert audit.metadata_ == {"audience": "travelers"}  # not the text


@pytest.mark.parametrize(
    ("audience", "expected"),
    [
        ("travelers", {"traveler"}),
        ("providers", {"provider"}),
        ("all", {"traveler", "provider", "admin"}),
    ],
)
async def test_only_active_people_of_the_audience_get_it(
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    outbox: Any,
    admin: User,
    audience: str,
    expected: set[str],
) -> None:
    people = {
        "traveler": await make_user(db_session),
        "provider": await make_provider(db_session),
        "admin": admin,
    }
    await make_user(db_session, status=UserStatus.suspended)
    assert (await _send(client, admin, audience)).status_code == 202
    await drain()
    assert Counter(await _recipients(db_session)) == Counter(str(people[k].id) for k in expected)
    assert outbox == []
    reader = people[sorted(expected)[-1]]
    [item] = (await client.get("/api/v1/notifications", headers=auth_headers(reader))).json()[
        "items"
    ]
    assert (item["title"], item["body"]) == (NEWS["title"], NEWS["body"])  # as typed
    assert (item["type"], item["category"], item["link"]) == (
        "announcement",
        "announcements",
        None,
    )


async def _crowd(session: AsyncSession, count: int) -> None:
    await session.execute(
        insert(User),
        [
            {
                "id": uuid7(),
                "name": f"T{i}",
                "email": f"crowd-{i}@example.com",
                "password_hash": "x",
                "role": UserRole.traveler,
                "status": UserStatus.active,
            }
            for i in range(count)
        ],
    )
    await session.commit()


async def test_a_big_audience_gets_it_exactly_once_even_after_an_error_midway(
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    admin: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _crowd(db_session, 1200)
    real, calls = NotificationService.ingest, 0

    async def ingest(self: NotificationService, request: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 501:  # the first of the second page
            raise ConnectionError("gone")
        return await real(self, request)

    monkeypatch.setattr(NotificationService, "ingest", ingest)
    assert (await _send(client, admin, "travelers")).status_code == 202
    await drain()
    event = await db_session.scalar(select(OutboxEvent).execution_options(populate_existing=True))
    assert event is not None and (event.status, event.attempts) == (OutboxStatus.pending, 1)
    await db_session.execute(
        update(OutboxEvent).values(available_at=utc_now() - timedelta(seconds=1))
    )
    await db_session.commit()
    await drain()
    recipients = await _recipients(db_session)
    assert len(recipients) == len(set(recipients)) == 1200
    channels = await db_session.execute(
        select(NotificationDelivery.channel, func.count()).group_by(NotificationDelivery.channel)
    )
    assert [tuple(row) for row in channels] == [(Channel.in_app, 1200)]


@pytest.mark.parametrize(
    "changes",
    [
        {"title": ""},
        {"title": "   "},
        {"title": "x" * 121},
        {"body": ""},
        {"body": "x" * 2001},
        {"audience": "admins"},
        {"created_by": "me"},
    ],
)
async def test_odd_announcements_are_refused(
    client: AsyncClient, db_session: AsyncSession, admin: User, changes: dict[str, str]
) -> None:
    r = await _send(client, admin, **changes)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")
    assert await db_session.scalar(select(func.count()).select_from(OutboxEvent)) == 0


async def test_the_eleventh_in_an_hour_is_refused_per_admin(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    app.state.rate_limiter = RateLimiter(enabled=True)
    for _ in range(10):
        assert (await _send(client, admin)).status_code == 202
    r = await _send(client, admin)
    assert (r.status_code, r.json()["error"]["code"]) == (429, "RATE_LIMITED")
    other = await make_user(db_session, role=UserRole.admin)
    assert (await _send(client, other)).status_code == 202
