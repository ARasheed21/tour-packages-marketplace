"""The outbox subscriber: turns each event into the notifications its rules ask for."""

from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import Envelope
from app.core.outbox import Subscriber
from app.modules.notifications.service import NotificationService
from app.modules.notifications.subscriptions import Subscriptions

ServiceFactory = Callable[[AsyncSession], NotificationService]


def make_consumer(subscriptions: Subscriptions, service_factory: ServiceFactory) -> Subscriber:
    """Runs in the relay's transaction: the notifications are saved together with the event's
    `processed` mark, so an event notifies exactly once. Any error fails the whole event, and
    the relay retries it and dead-letters it after its last attempt."""

    async def consume(session: AsyncSession, envelope: Envelope) -> None:
        service = service_factory(session)
        for request in subscriptions.requests_for(envelope):
            await service.ingest(request)

    return consume
