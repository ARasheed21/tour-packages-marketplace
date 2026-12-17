"""The notification tables' own rules (spec D§8.1)."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.notifications import Category, Channel, Priority
from app.core.clock import utc_now
from app.modules.notifications.models import (
    AttemptOutcome,
    DeliveryStatus,
    Notification,
    NotificationAttempt,
    NotificationDelivery,
)


def _notification(key: str = "k1") -> Notification:
    return Notification(
        recipient_id="r1",
        type="booking_accepted",
        category=Category.bookings,
        priority=Priority.high,
        data={},
        title="t",
        body="b",
        in_app=True,
        idempotency_key=key,
    )


def _delivery(n: Notification, channel: Channel = Channel.email) -> NotificationDelivery:
    return NotificationDelivery(
        notification_id=n.id, channel=channel, status=DeliveryStatus.pending, priority=n.priority
    )


async def test_an_idempotency_key_is_used_once(db_session: AsyncSession) -> None:
    db_session.add(_notification())
    await db_session.flush()
    db_session.add(_notification())
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            await db_session.flush()


async def test_one_delivery_per_channel(db_session: AsyncSession) -> None:
    n = _notification()
    db_session.add(n)
    await db_session.flush()
    db_session.add_all([_delivery(n), _delivery(n, Channel.in_app)])
    await db_session.flush()
    db_session.add(_delivery(n))
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            await db_session.flush()


async def test_deleting_a_notification_deletes_its_deliveries_and_attempts(
    db_session: AsyncSession,
) -> None:
    n = _notification()
    db_session.add(n)
    await db_session.flush()
    d = _delivery(n)
    db_session.add(d)
    await db_session.flush()
    now = utc_now()
    db_session.add(
        NotificationAttempt(
            delivery_id=d.id,
            attempt=1,
            provider="mailjet",
            started_at=now,
            finished_at=now,
            outcome=AttemptOutcome.sent,
        )
    )
    await db_session.flush()
    await db_session.delete(n)
    await db_session.flush()
    for model in (NotificationDelivery, NotificationAttempt):
        assert await db_session.scalar(select(func.count()).select_from(model)) == 0
