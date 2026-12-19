"""Keep the tables small and personal data no longer than needed (spec D§11 item 4).

A limited number of rows per table and run: the tick's time is short, and the next one goes on.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import CursorResult, delete, select, update

from app.core.outbox import OutboxEvent, OutboxStatus
from app.core.worker import Sessions
from app.modules.notifications.models import DeliveryStatus, Notification, NotificationDelivery

# The reminders rely on this: an event's dedupe key goes with it (see app/integrations).
EVENTS_KEPT = timedelta(days=30)  # processed ones; pending and dead events stay
ADDRESSES_KEPT = timedelta(days=30)  # after the delivery's final state
NOTIFICATIONS_KEPT = timedelta(days=180)

LIMIT = 1000

D, E, N = NotificationDelivery, OutboxEvent, Notification
_FINAL = (DeliveryStatus.sent, DeliveryStatus.dead, DeliveryStatus.skipped)


async def purge(sessions: Sessions, now: datetime, limit: int = LIMIT) -> int:
    """How many rows were deleted or cleared. Two runs at once skip each other's rows."""
    old_events = select(E.id).where(
        E.status == OutboxStatus.processed, E.processed_at < now - EVENTS_KEPT
    )
    old_addresses = select(D.id).where(
        D.address.is_not(None), D.status.in_(_FINAL), D.updated_at < now - ADDRESSES_KEPT
    )
    old_notifications = select(N.id).where(N.created_at < now - NOTIFICATIONS_KEPT)

    def some(stmt: Any) -> Any:
        return stmt.limit(limit).with_for_update(skip_locked=True).scalar_subquery()

    total = 0
    for stmt in (
        delete(E).where(E.id.in_(some(old_events))),
        # Deliveries and attempts go with their notification.
        delete(N).where(N.id.in_(some(old_notifications))),
        # updated_at keeps saying when the delivery reached its final state.
        update(D)
        .where(D.id.in_(some(old_addresses)))
        .values(address=None, updated_at=D.updated_at),
    ):
        async with sessions() as session, session.begin():
            result = await session.execute(stmt.execution_options(synchronize_session=False))
            assert isinstance(result, CursorResult)
            total += result.rowcount
    return total
