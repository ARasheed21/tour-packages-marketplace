"""Business events from the outbox (N§6.3)."""

from datetime import UTC

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import Envelope
from app.modules.analytics.context import AnalyticsContext
from app.modules.analytics.ingest import KEPT, Ingest, count_drops
from app.modules.analytics.ports import EventMapper

log = structlog.get_logger()


class AnalyticsSubscriber:
    """Counts the host's own events. It never fails the event: all subscribers share one
    savepoint in the relay, so an error here would also undo and delay the emails about it.
    Its writes are in a savepoint of their own, and every error ends here."""

    def __init__(self, ctx: AnalyticsContext, mapper: EventMapper) -> None:
        self._ctx = ctx
        self._mapper = mapper

    async def __call__(self, session: AsyncSession, envelope: Envelope) -> None:
        if not self._ctx.enabled:
            self._ctx.count("server", "off")
            return
        try:
            async with session.begin_nested():
                event = await self._mapper(session, envelope)
                outcome = await Ingest(session, self._ctx).server(event) if event else None
        except Exception as exc:
            # The class only: a message can hold values from the event.
            log.warning(
                "analytics_event_failed", event_type=envelope.type, error_type=type(exc).__name__
            )
            outcome = "failed"
        if outcome is None:
            return
        self._ctx.count("server", outcome)
        if outcome in KEPT:
            return
        try:
            async with session.begin_nested():
                today = self._ctx.clock().astimezone(UTC).date()
                await count_drops(session, today, "server", {outcome: 1})
        except Exception as exc:
            log.warning("analytics_drop_not_counted", error_type=type(exc).__name__)
