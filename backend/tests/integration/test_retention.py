"""Old rows go away a little at a time (spec D§11 item 4)."""

import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.contracts.notifications import Category, Channel, Priority
from app.core.clock import utc_now
from app.core.outbox import OutboxEvent, OutboxStatus
from app.integrations.notifications import REVIEW_REMINDER_AFTER, REVIEW_REMINDER_UNTIL
from app.modules.notifications.models import (
    AttemptOutcome,
    DeliveryStatus,
    Notification,
    NotificationAttempt,
    NotificationDelivery,
)
from app.modules.notifications.retention import EVENTS_KEPT, purge

Sessions = async_sessionmaker[AsyncSession]
NOW = utc_now()


@pytest.fixture
def worker_sessions(app: FastAPI) -> Sessions:
    maker: Sessions = app.state.worker.sessions
    return maker


async def _event(
    session: AsyncSession, status: OutboxStatus, days: int, key: str | None = None
) -> uuid.UUID:
    moment = NOW - timedelta(days=days)
    event = OutboxEvent(
        id=uuid7(),
        type="TourApproved",
        version=1,
        payload={},
        dedupe_key=key,
        status=status,
        created_at=moment,
        processed_at=moment if status is OutboxStatus.processed else None,
    )
    session.add(event)
    await session.flush()
    return event.id


async def _delivery(
    session: AsyncSession, status: DeliveryStatus, days: int, *, created: datetime | None = None
) -> NotificationDelivery:
    moment = NOW - timedelta(days=days)
    n = Notification(
        recipient_id="r",
        type="booking_accepted",
        category=Category.bookings,
        priority=Priority.high,
        data={},
        title="t",
        body="b",
        in_app=True,
        idempotency_key=f"test:{uuid.uuid4()}",
        created_at=created or moment,
    )
    session.add(n)
    await session.flush()
    d = NotificationDelivery(
        notification_id=n.id,
        channel=Channel.email,
        address="mona@example.com",
        status=status,
        priority=Priority.high,
        created_at=created or moment,
        updated_at=moment,
    )
    session.add(d)
    await session.flush()
    session.add(
        NotificationAttempt(
            delivery_id=d.id,
            attempt=1,
            provider="mailjet",
            started_at=moment,
            finished_at=moment,
            outcome=AttemptOutcome.sent,
        )
    )
    await session.flush()
    return d


async def _count(session: AsyncSession, model: Any) -> int:
    return await session.scalar(select(func.count()).select_from(model)) or 0


async def test_only_old_processed_events_go(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    await _event(db_session, OutboxStatus.processed, 31)
    kept = {
        await _event(db_session, OutboxStatus.processed, 29),
        await _event(db_session, OutboxStatus.pending, 90),
        await _event(db_session, OutboxStatus.dead, 90),
    }
    assert await purge(worker_sessions, NOW) == 1
    assert set(await db_session.scalars(select(OutboxEvent.id))) == kept
    assert await purge(worker_sessions, NOW) == 0


async def test_addresses_go_30_days_after_the_final_state(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    S = DeliveryStatus
    old = [await _delivery(db_session, s, 31) for s in (S.sent, S.dead, S.skipped)]
    waiting = [await _delivery(db_session, s, 31) for s in (S.pending, S.failed, S.sending)]
    fresh = await _delivery(db_session, S.sent, 29)
    # Created long ago, but sent only lately.
    late = await _delivery(db_session, S.sent, 5, created=NOW - timedelta(days=40))
    assert await purge(worker_sessions, NOW) == 3
    for d in [*old, *waiting, fresh, late]:
        await db_session.refresh(d)
    assert [d.address for d in old] == [None] * 3
    assert {d.address for d in [*waiting, fresh, late]} == {"mona@example.com"}
    assert await purge(worker_sessions, NOW) == 0


async def test_notifications_go_after_180_days_with_everything_below_them(
    db_session: AsyncSession, worker_sessions: Sessions
) -> None:
    await _delivery(db_session, DeliveryStatus.sent, 181)
    kept = await _delivery(db_session, DeliveryStatus.sent, 179)
    await purge(worker_sessions, NOW)
    assert list(await db_session.scalars(select(Notification.id))) == [kept.notification_id]
    assert await _count(db_session, NotificationDelivery) == 1
    assert await _count(db_session, NotificationAttempt) == 1


@pytest.mark.parametrize("nested_loops", [False, True])
async def test_each_run_takes_at_most_the_limit_per_table(
    db_session: AsyncSession, worker_sessions: Sessions, nested_loops: bool
) -> None:
    if nested_loops:  # a plan PostgreSQL may choose: it runs a subquery once per row
        await db_session.execute(text("SET LOCAL plan_cache_mode = force_custom_plan"))
        for method in ("hashjoin", "mergejoin", "hashagg", "sort", "material", "indexscan"):
            await db_session.execute(text(f"SET LOCAL enable_{method} = off"))
    for _ in range(5):
        await _event(db_session, OutboxStatus.processed, 31)
        await _delivery(db_session, DeliveryStatus.sent, 31)
        await _delivery(db_session, DeliveryStatus.pending, 181)
    assert await purge(worker_sessions, NOW, limit=2) == 6
    assert await _count(db_session, OutboxEvent) == 3
    assert await _count(db_session, Notification) == 8
    assert await purge(worker_sessions, NOW, limit=2) == 6
    assert await purge(worker_sessions, NOW, limit=2) == 3
    assert await purge(worker_sessions, NOW, limit=2) == 0


def test_a_review_reminder_is_never_due_again_once_its_event_is_gone() -> None:
    """The event holds the dedupe key. It is published at the earliest REVIEW_REMINDER_AFTER the
    tour, so it must outlive the last day on which that tour can be asked about."""
    assert REVIEW_REMINDER_UNTIL < REVIEW_REMINDER_AFTER + EVENTS_KEPT
