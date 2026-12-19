"""Which emails a person gets (spec D§8.4): preferences and the daily cap."""

from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import BookingAcceptedData, BookingSummary
from app.contracts.notifications import Category, Channel, Priority
from app.core.clock import utc_now
from app.core.outbox import publish
from app.modules.notifications.models import DeliveryStatus, Notification, NotificationDelivery
from app.modules.providers.events import recipient_of
from app.modules.users.models import User
from tests.conftest import Drain
from tests.factories import make_provider, make_user
from tests.helpers import auth_headers

URL = "/api/v1/me/notification-preferences"
DEFAULTS = [
    {"category": "account", "email": True, "locked": True},
    {"category": "bookings", "email": True, "locked": False},
    {"category": "tours", "email": True, "locked": False},
    {"category": "reviews", "email": True, "locked": False},
    {"category": "reminders", "email": True, "locked": False},
]


@pytest.fixture
async def sara(db_session: AsyncSession) -> User:
    return await make_user(db_session, email="sara@example.com")


async def _put(client: AsyncClient, user: User, *items: tuple[str, bool]) -> Any:
    body = {"items": [{"category": c, "email": e} for c, e in items]}
    return await client.put(URL, headers=auth_headers(user), json=body)


async def _accept(session: AsyncSession, traveler: User) -> None:
    """The event of an accepted booking."""
    provider = await make_provider(session)
    data = BookingAcceptedData(
        booking=BookingSummary(
            booking_id=uuid4(),
            tour_id=uuid4(),
            tour_title="Nile Cruise",
            tour_date=utc_now().date(),
            travelers=2,
            total_price="300.00",  # type: ignore[arg-type]
        ),
        note=None,
        traveler=recipient_of(traveler),
        provider=recipient_of(provider),
    )
    await publish(session, data, actor_id=provider.id)
    await session.commit()


async def _deliveries(session: AsyncSession, user: User) -> dict[str, tuple[str, str | None]]:
    """Of the person's newest notification: channel -> (status, skip reason)."""
    newest = await session.scalar(
        select(Notification.id)
        .where(Notification.recipient_id == str(user.id))
        .order_by(Notification.id.desc())
        .limit(1)
    )
    rows = await session.scalars(
        select(NotificationDelivery)
        .where(NotificationDelivery.notification_id == newest)
        .execution_options(populate_existing=True)
    )
    return {d.channel.value: (d.status.value, d.skip_reason) for d in rows}


async def test_the_defaults(client: AsyncClient, sara: User) -> None:
    r = await client.get(URL, headers=auth_headers(sara))
    assert (r.status_code, r.json()) == (200, {"items": DEFAULTS})


async def test_turning_bookings_off_keeps_the_inbox_and_skips_the_email(
    client: AsyncClient, db_session: AsyncSession, drain: Drain, outbox: Any, sara: User
) -> None:
    r = await _put(client, sara, ("bookings", False))
    assert r.status_code == 200, r.text
    changed = [d | {"email": False} if d["category"] == "bookings" else d for d in DEFAULTS]
    assert r.json() == {"items": changed}
    assert (await client.get(URL, headers=auth_headers(sara))).json() == {"items": changed}

    await _accept(db_session, sara)
    await drain()
    assert outbox == []
    assert await _deliveries(db_session, sara) == {
        "in_app": ("sent", None),
        "email": ("skipped", "preference_off"),
    }

    r = await _put(client, sara, ("bookings", True))  # and on again
    assert r.json() == {"items": DEFAULTS}
    await _accept(db_session, sara)
    await drain()
    assert [to for to, _, _ in outbox] == ["sara@example.com"]


async def test_preferences_are_per_person(
    client: AsyncClient, db_session: AsyncSession, drain: Drain, outbox: Any, sara: User
) -> None:
    omar = await make_user(db_session, email="omar@example.com")
    await _put(client, sara, ("bookings", False), ("reviews", False))
    r = await client.get(URL, headers=auth_headers(omar))
    assert r.json() == {"items": DEFAULTS}
    await _accept(db_session, omar)
    await drain()
    assert [to for to, _, _ in outbox] == ["omar@example.com"]


@pytest.mark.parametrize(
    "item", [("account", False), ("announcements", True)], ids=["account off", "announcements on"]
)
async def test_locked_categories_cannot_change_and_nothing_else_is_saved(
    client: AsyncClient, sara: User, item: tuple[str, bool]
) -> None:
    r = await _put(client, sara, ("bookings", False), item)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "PREFERENCE_LOCKED")
    assert r.json()["error"]["details"] == {"category": item[0]}
    assert (await client.get(URL, headers=auth_headers(sara))).json() == {"items": DEFAULTS}


async def test_sending_the_whole_list_back_is_fine(client: AsyncClient, sara: User) -> None:
    """A form may send every row it was given, the locked one unchanged."""
    r = await _put(client, sara, *[(str(d["category"]), bool(d["email"])) for d in DEFAULTS])
    assert (r.status_code, r.json()) == (200, {"items": DEFAULTS})


@pytest.mark.parametrize(
    "body",
    [
        {"items": [{"category": "sports", "email": False}]},
        {"items": [{"category": "bookings", "email": False, "sms": True}]},
        {"items": [{"category": "bookings", "email": "maybe"}]},
        {
            "items": [
                {"category": "bookings", "email": False},
                {"category": "bookings", "email": True},
            ]
        },
        {},
    ],
    ids=["unknown category", "extra field", "not a bool", "twice", "no items"],
)
async def test_odd_bodies_are_refused(client: AsyncClient, sara: User, body: Any) -> None:
    r = await client.put(URL, headers=auth_headers(sara), json=body)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")


async def test_the_51st_email_of_the_day_is_skipped_but_still_in_the_inbox(
    app: FastAPI, db_session: AsyncSession, drain: Drain, outbox: Any, sara: User
) -> None:
    assert app.state.settings.notification_email_daily_cap == 50
    for i in range(50):
        n = Notification(
            recipient_id=str(sara.id),
            type="booking_accepted",
            category=Category.bookings,
            priority=Priority.high,
            data={},
            title="t",
            body="b",
            in_app=True,
            idempotency_key=f"test:{i}",
        )
        db_session.add(n)
        await db_session.flush()
        db_session.add(
            NotificationDelivery(
                notification_id=n.id,
                channel=Channel.email,
                address="sara@example.com",
                status=DeliveryStatus.sent,
                priority=Priority.high,
            )
        )
    await db_session.commit()
    await _accept(db_session, sara)
    await drain()
    assert outbox == []
    assert await _deliveries(db_session, sara) == {
        "in_app": ("sent", None),
        "email": ("skipped", "daily_cap"),
    }
