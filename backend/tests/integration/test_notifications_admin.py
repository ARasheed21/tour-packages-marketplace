"""What admins see and do about notifications (spec D§10): deliveries, retry, direct send."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.notifications import Category, Channel, Priority
from app.core.clock import utc_now
from app.modules.audit.models import AuditEvent
from app.modules.notifications.models import (
    AttemptOutcome,
    DeliveryStatus,
    Notification,
    NotificationAttempt,
    NotificationDelivery,
)
from app.modules.users.models import User, UserRole, UserStatus
from tests.conftest import Drain
from tests.factories import make_user
from tests.helpers import auth_headers

URL = "/api/v1/admin/notifications"
TOUR = {"tour_id": str(uuid.uuid4()), "tour_title": "Alps"}


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


@pytest.fixture
async def mona(db_session: AsyncSession) -> User:
    return await make_user(db_session, email="mona@example.com")


async def _add(
    session: AsyncSession,
    recipient: str = "r1",
    status: DeliveryStatus = DeliveryStatus.dead,
    *,
    type_: str = "booking_accepted",
    address: str | None = "mona@example.com",
    ago: timedelta = timedelta(),
    tries: int = 0,
) -> NotificationDelivery:
    """A notification with an in-app delivery and this email delivery, which is returned."""
    created = utc_now() - ago
    n = Notification(
        recipient_id=recipient,
        type=type_,
        category=Category.bookings,
        priority=Priority.high,
        data={"secret": "variables"},
        title="Booking accepted",
        body="Nile Cruise is confirmed.",
        in_app=True,
        idempotency_key=f"test:{uuid.uuid4()}",
        created_at=created,
    )
    session.add(n)
    await session.flush()
    in_app = NotificationDelivery(
        notification_id=n.id,
        priority=Priority.high,
        created_at=created,
        channel=Channel.in_app,
        status=DeliveryStatus.sent,
        provider="in_app",
    )
    session.add(in_app)
    await session.flush()
    email = NotificationDelivery(
        notification_id=n.id,
        priority=Priority.high,
        created_at=created,
        channel=Channel.email,
        status=status,
        address=address,
        subject="Subject",
        body="Email body",
        attempts=tries,
        last_error_code="http_503" if tries else None,
    )
    session.add(email)
    await session.flush()
    for i in range(tries):
        session.add(
            NotificationAttempt(
                delivery_id=email.id,
                attempt=i + 1,
                provider="mailjet",
                started_at=created + timedelta(minutes=i),
                finished_at=created + timedelta(minutes=i, seconds=1),
                outcome=AttemptOutcome.transient,
                error_code="http_503",
            )
        )
    await session.flush()
    return email


async def _list(client: AsyncClient, admin: User, **params: Any) -> dict[str, Any]:
    r = await client.get(URL, headers=auth_headers(admin), params=params)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


# --- list ------------------------------------------------------------------------


async def test_the_list_filters_and_counts(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    dead = await _add(db_session, "r1", DeliveryStatus.dead)
    sent = await _add(db_session, "r2", DeliveryStatus.sent, type_="tour_approved")
    old = await _add(db_session, "r3", DeliveryStatus.dead, ago=timedelta(days=5))

    async def ids(**params: Any) -> list[str]:
        body = await _list(client, admin, channel="email", **params)
        assert body["page"]["total"] == len(body["items"])
        return [i["id"] for i in body["items"]]

    assert await ids() == [str(old.id), str(sent.id), str(dead.id)]  # newest id first
    assert await ids(status="dead") == [str(old.id), str(dead.id)]
    assert await ids(type="tour_approved") == [str(sent.id)]
    assert await ids(recipient_id="r3") == [str(old.id)]
    old_day = old.created_at.date()
    assert await ids(date_to=str(old_day)) == [str(old.id)]  # the whole last day
    assert await ids(date_from=str(old_day)) == [str(old.id), str(sent.id), str(dead.id)]
    assert await ids(date_from=str(old_day + timedelta(days=1))) == [str(sent.id), str(dead.id)]
    assert (await _list(client, admin))["page"]["total"] == 6  # with the in-app ones


async def test_the_address_is_masked_and_the_texts_stay_out_of_the_list(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    email = await _add(db_session, tries=1)
    body = await _list(client, admin, channel="email")
    [item] = body["items"]
    assert item == {
        "id": str(email.id),
        "notification_id": str(email.notification_id),
        "recipient_id": "r1",
        "type": "booking_accepted",
        "channel": "email",
        "status": "dead",
        "skip_reason": None,
        "attempts": 1,
        "provider": None,
        "last_error_code": "http_503",
        "address_masked": "m***@example.com",
        "next_attempt_at": None,
        "sent_at": None,
        "created_at": item["created_at"],
    }
    assert "mona@example.com" not in str(await _list(client, admin))


async def test_the_list_has_pages(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    for i in range(3):
        await _add(db_session, f"r{i}")
    first = await _list(client, admin, limit=4)
    assert (len(first["items"]), first["page"]["total"]) == (4, 6)
    second = await _list(client, admin, limit=4, cursor=first["page"]["next_cursor"])
    assert len(second["items"]) == 2 and second["page"]["next_cursor"] is None
    assert len({i["id"] for i in first["items"] + second["items"]}) == 6


# --- detail and retry ------------------------------------------------------------


async def test_the_detail_shows_every_attempt(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    email = await _add(db_session, tries=2)
    r = await client.get(f"{URL}/{email.notification_id}", headers=auth_headers(admin))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["id"], body["title"]) == (str(email.notification_id), "Booking accepted")
    assert {d["channel"]: d["status"] for d in body["deliveries"]} == {
        "in_app": "sent",
        "email": "dead",
    }
    tries = [(a["attempt"], a["provider"], a["outcome"], a["error_code"]) for a in body["attempts"]]
    assert tries == [
        (1, "mailjet", "transient", "http_503"),
        (2, "mailjet", "transient", "http_503"),
    ]
    assert {a["delivery_id"] for a in body["attempts"]} == {str(email.id)}
    assert "mona@example.com" not in r.text and "variables" not in r.text
    missing = await client.get(f"{URL}/{uuid.uuid4()}", headers=auth_headers(admin))
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "NOT_FOUND")


@pytest.mark.parametrize("status", [DeliveryStatus.dead, DeliveryStatus.failed])
async def test_a_retried_email_is_sent(
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    outbox: Any,
    admin: User,
    status: DeliveryStatus,
) -> None:
    email = await _add(db_session, status=status, tries=6)
    email.next_attempt_at = utc_now() + timedelta(hours=4)
    await db_session.commit()
    r = await client.post(f"{URL}/{email.notification_id}/retry", headers=auth_headers(admin))
    assert r.status_code == 200, r.text
    [queued] = [d for d in r.json()["deliveries"] if d["channel"] == "email"]
    assert (queued["status"], queued["attempts"]) == ("pending", 0)
    assert len(r.json()["attempts"]) == 6  # the history stays
    audit = await db_session.scalar(select(AuditEvent))
    assert audit is not None
    assert (audit.action, audit.entity_type, audit.entity_id, audit.actor_id) == (
        "notification.retried",
        "notification",
        email.notification_id,
        admin.id,
    )
    assert "mona" not in str(audit.metadata_)
    assert outbox == []
    await drain()
    assert [to for to, _, _ in outbox] == ["mona@example.com"]
    await db_session.refresh(email)
    assert (email.status, email.attempts) == (DeliveryStatus.sent, 1)


async def test_a_retry_and_a_direct_send_wake_the_worker(
    app: FastAPI, client: AsyncClient, sessions: Any
) -> None:
    """With real commits, as in production: a savepoint wakes nobody."""
    from app.core.db import get_session

    async def real_session() -> Any:
        async with sessions() as s:
            yield s

    app.dependency_overrides[get_session] = real_session
    async with sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        email = await _add(s)
        await s.commit()
    wakeup = app.state.notification_wakeup
    wakeup.clear()
    r = await client.post(f"{URL}/{email.notification_id}/retry", headers=auth_headers(admin))
    assert r.status_code == 200 and wakeup.is_set()
    wakeup.clear()
    assert (await _send(client, admin, str(admin.id))).status_code == 202
    assert wakeup.is_set()


@pytest.mark.parametrize(
    ("status", "address"),
    [
        (DeliveryStatus.sent, "a@example.com"),
        (DeliveryStatus.pending, "a@example.com"),
        (DeliveryStatus.sending, "a@example.com"),
        (DeliveryStatus.skipped, "a@example.com"),
        (DeliveryStatus.dead, None),  # retention took the address
    ],
)
async def test_nothing_to_retry(
    client: AsyncClient,
    db_session: AsyncSession,
    admin: User,
    status: DeliveryStatus,
    address: str | None,
) -> None:
    email = await _add(db_session, status=status, address=address)
    r = await client.post(f"{URL}/{email.notification_id}/retry", headers=auth_headers(admin))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "NOTHING_TO_RETRY")
    await db_session.refresh(email)
    assert email.status is status
    r = await client.post(f"{URL}/{uuid.uuid4()}/retry", headers=auth_headers(admin))
    assert r.status_code == 404


# --- direct send -----------------------------------------------------------------


async def _send(
    client: AsyncClient, admin: User, to: str, key: str | None = None, **changes: Any
) -> Any:
    body = {"recipient_id": to, "type": "tour_approved", "data": TOUR} | changes
    headers = auth_headers(admin) | ({"Idempotency-Key": key} if key else {})
    return await client.post(URL, headers=headers, json=body)


async def test_a_direct_send_reaches_inbox_and_email(
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    outbox: Any,
    admin: User,
    mona: User,
) -> None:
    r = await _send(client, admin, str(mona.id))
    assert r.status_code == 202, r.text
    assert sorted((d["channel"], d["status"]) for d in r.json()["deliveries"]) == [
        ("email", "pending"),
        ("in_app", "sent"),
    ]
    await drain()
    assert [(to, s) for to, s, _ in outbox] == [("mona@example.com", "Your tour was approved")]
    inbox = (await client.get("/api/v1/notifications", headers=auth_headers(mona))).json()
    assert [i["id"] for i in inbox["items"]] == [r.json()["id"]]
    audit = await db_session.scalar(select(AuditEvent))
    assert audit is not None and audit.action == "notification.sent"
    assert audit.metadata_ == {"type": "tour_approved"}


async def test_the_recipient_id_may_be_written_another_way(
    client: AsyncClient, admin: User, mona: User
) -> None:
    r = await _send(client, admin, str(mona.id).upper(), channel="in_app")
    assert [d["channel"] for d in r.json()["deliveries"]] == ["in_app"]
    inbox = (await client.get("/api/v1/notifications", headers=auth_headers(mona))).json()
    assert len(inbox["items"]) == 1


async def test_bad_types_and_data_are_explained(
    client: AsyncClient, db_session: AsyncSession, admin: User, mona: User
) -> None:
    to = str(mona.id)
    r = await _send(client, admin, to, type="nope")
    assert (r.status_code, r.json()["error"]["code"]) == (422, "UNKNOWN_TEMPLATE")
    r = await _send(client, admin, to, data={"tour_title": "Alps"})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "TEMPLATE_DATA_INVALID")
    assert r.json()["error"]["details"] == {"missing": ["tour_id"]}
    data = {
        "booking_id": "1",
        "tour_title": "Alps",
        "tour_date": "someday",
        "starts_at": None,  # an event from before tours had start times
        "time_zone": None,
        "travelers": 2,
        "note": None,
    }
    r = await _send(client, admin, to, type="booking_accepted", data=data)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "TEMPLATE_DATA_INVALID")
    assert r.json()["error"]["details"] == {"part": "booking_accepted.in_app.body"}
    assert await db_session.scalar(select(func.count()).select_from(Notification)) == 0


async def test_unknown_and_suspended_recipients_do_not_exist(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    suspended = await make_user(db_session, status=UserStatus.suspended)
    for to in (str(uuid.uuid4()), "not-a-uuid", str(suspended.id)):
        r = await _send(client, admin, to)
        assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")


async def test_the_same_key_sends_once(
    client: AsyncClient, db_session: AsyncSession, admin: User, mona: User
) -> None:
    first = await _send(client, admin, str(mona.id), "k1")
    again = await _send(client, admin, str(mona.id), "k1")
    assert (first.status_code, again.status_code) == (202, 202)
    assert again.json()["id"] == first.json()["id"]
    r = await _send(client, admin, str(mona.id), "k1", data=TOUR | {"tour_title": "Other"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "IDEMPOTENCY_CONFLICT")
    assert await db_session.scalar(select(func.count()).select_from(AuditEvent)) == 1
    other = await make_user(db_session, role=UserRole.admin)  # keys are per admin
    assert (await _send(client, other, str(mona.id), "k1")).json()["id"] != first.json()["id"]
    plain = [(await _send(client, admin, str(mona.id))).json()["id"] for _ in range(2)]
    assert len(set(plain)) == 2  # without a key, each request is its own


@pytest.mark.parametrize(
    "changes",
    [
        {"channel": "sms"},
        {"data": {"tour_id": "1", "tour_title": "a\x00b"}},
        {"data": {"tour_id": "1", "tour_title": {"deep": ["\x00"]}}},
        {"data": {"tour_id": "1", "tour_title": "x", "\x00": 1}},
        {"extra": 1},
        # An in-app only type cannot go by email.
        {"type": "announcement", "channel": "email", "data": {"title": "a", "body": "b"}},
    ],
)
async def test_odd_requests_are_refused(
    client: AsyncClient, admin: User, mona: User, changes: dict[str, Any]
) -> None:
    r = await _send(client, admin, str(mona.id), **changes)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")


@pytest.mark.parametrize(
    "title",
    ['"\\ud800"', "NaN", "1e999", "[" * 60 + "]" * 60],
    ids=["surrogate", "nan", "inf", "deep"],
)
async def test_values_the_database_cannot_hold_are_refused(
    client: AsyncClient, admin: User, mona: User, title: str
) -> None:
    body = (
        f'{{"recipient_id": "{mona.id}", "type": "tour_approved",'
        f' "data": {{"tour_id": "1", "tour_title": {title}}}}}'
    )
    headers = auth_headers(admin) | {"Content-Type": "application/json"}
    r = await client.post(URL, headers=headers, content=body)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")


async def test_a_skipped_email_shows_why(client: AsyncClient, admin: User, mona: User) -> None:
    await client.put(
        "/api/v1/me/notification-preferences",
        headers=auth_headers(mona),
        json={"items": [{"category": "tours", "email": False}]},
    )
    r = await _send(client, admin, str(mona.id))
    assert {"channel": "email", "status": "skipped"} in r.json()["deliveries"]
    body = await _list(client, admin, status="skipped")
    assert [i["skip_reason"] for i in body["items"]] == ["preference_off"]
