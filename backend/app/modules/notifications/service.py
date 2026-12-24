"""Ingest: the one way in for every notification (D§8.5)."""

import uuid
from dataclasses import dataclass
from datetime import datetime, time

import structlog
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.contracts.notifications import Channel, NotificationRequest, RecipientContact
from app.core.clock import utc_now
from app.core.config import Settings
from app.core.logging import mask_email
from app.core.outbox import OutboxEvent
from app.modules.notifications.models import DeliveryStatus, Notification, NotificationDelivery
from app.modules.notifications.ports import RecipientDirectory
from app.modules.notifications.preferences import EMAIL_ALLOWED, LOCKED, PRIORITY, email_enabled
from app.modules.notifications.repository import PreferenceRepository
from app.modules.notifications.templates import Rendered, Template, TemplateRegistry

log = structlog.get_logger()

# The channels this version can deliver.
SUPPORTED = (Channel.in_app, Channel.email)


def deliverable(template: Template) -> list[Channel]:
    """The template's channels that this version can deliver its category by."""
    return [
        c
        for c in template.channels
        if c in SUPPORTED and (c is not Channel.email or template.category in EMAIL_ALLOWED)
    ]


class RecipientNotFound(Exception):
    """Nobody to notify under this id (unknown, or a suspended account)."""


class IdempotencyConflict(Exception):
    """The key was used before with a different request."""


@dataclass(frozen=True)
class IngestResult:
    notification_id: uuid.UUID
    created: bool
    deliveries: list[tuple[Channel, DeliveryStatus]]


class NotificationService:
    def __init__(
        self,
        session: AsyncSession,
        registry: TemplateRegistry,
        directory: RecipientDirectory,
        settings: Settings,
    ) -> None:
        self.session = session
        self.registry = registry
        self.directory = directory
        self.settings = settings

    async def ingest(self, request: NotificationRequest) -> IngestResult:
        """Render and store a notification with one delivery per channel. Does not commit.

        The same idempotency key twice gives the first notification back. Raises
        UnknownTemplate, TemplateError, RecipientNotFound and IdempotencyConflict."""
        if existing := await self._existing(request):
            return existing
        contact = request.recipient or await self.directory.resolve(
            self.session, request.recipient_id
        )
        if contact is None:
            raise RecipientNotFound(request.recipient_id)
        template = self.registry.get(request.type, contact.locale)
        channels = [
            c
            for c in deliverable(template)
            if (request.channels is None or c in request.channels)
            and (request.channel is None or c == request.channel)
        ]
        context = {**request.data, "site_url": self.settings.site_url}
        rendered = self.registry.render(request.type, contact.locale, context)
        priority = PRIORITY[template.category]

        # The directory's spelling of the id: the inbox is looked up by it.
        recipient_id = contact.user_id

        stmt = (
            pg_insert(Notification)
            .values(
                id=uuid7(),
                recipient_id=recipient_id,
                type=request.type,
                category=template.category,
                priority=priority,
                data=request.data,
                title=rendered.title,
                body=rendered.body,
                link=rendered.link,
                in_app=Channel.in_app in channels,
                source_event_id=request.source_event_id,
                idempotency_key=request.idempotency_key,
                request_hash=request.request_hash,
            )
            .on_conflict_do_nothing(index_elements=["idempotency_key"])
            .returning(Notification.id)
        )
        notification_id = (await self.session.execute(stmt)).scalar_one_or_none()
        if notification_id is None:  # the same key, a moment ago
            found = await self._existing(request)
            assert found is not None
            return found

        deliveries: list[tuple[Channel, DeliveryStatus]] = []
        now = utc_now()
        for channel in channels:
            row = NotificationDelivery(
                notification_id=notification_id, channel=channel, priority=priority
            )
            if channel is Channel.in_app:
                row.status = DeliveryStatus.sent
                row.sent_at = now
                row.provider = "in_app"
            else:
                await self._prepare_email(
                    row, recipient_id, contact, template, rendered, now, request.source_event_id
                )
            self.session.add(row)
            deliveries.append((channel, row.status))
        await self.session.flush()
        log.info(
            "notification_created",
            notification_id=str(notification_id),
            type=request.type,
            deliveries={c.value: s.value for c, s in deliveries},
        )
        return IngestResult(notification_id, True, deliveries)

    async def _prepare_email(
        self,
        row: NotificationDelivery,
        recipient_id: str,
        contact: RecipientContact,
        template: Template,
        rendered: Rendered,
        now: datetime,
        source_event_id: uuid.UUID | None,
    ) -> None:
        row.subject = rendered.subject
        row.body = rendered.email_body
        category = template.category
        stored = None
        if category in EMAIL_ALLOWED and category not in LOCKED:
            stored = (await PreferenceRepository(self.session).email(recipient_id)).get(category)
        if not email_enabled(category, stored):
            row.status, row.skip_reason = DeliveryStatus.skipped, "preference_off"
        elif not contact.email:
            row.status, row.skip_reason = DeliveryStatus.skipped, "no_address"
        elif not template.uncapped and await self._over_daily_cap(contact.email, now):
            row.address = contact.email
            row.status, row.skip_reason = DeliveryStatus.skipped, "daily_cap"
            log.warning("notification_email_capped", to=mask_email(contact.email))
        elif not template.uncapped and await self._caused_too_many(source_event_id, now):
            row.address = contact.email
            row.status, row.skip_reason = DeliveryStatus.skipped, "sender_cap"
            log.warning("notification_email_sender_capped", source_event_id=str(source_event_id))
        else:
            row.address = contact.email
            row.status = DeliveryStatus.pending
            row.next_attempt_at = now

    async def _over_daily_cap(self, address: str, now: datetime) -> bool:
        """Counted from the table, so it holds across restarts and processes. The lock makes
        two ingests for one address count one after the other."""
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"email-cap:{address}"}
        )
        midnight = datetime.combine(now.date(), time(), tzinfo=now.tzinfo)
        counted = await self.session.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .where(
                NotificationDelivery.channel == Channel.email,
                NotificationDelivery.address == address,
                NotificationDelivery.created_at >= midnight,
                NotificationDelivery.status != DeliveryStatus.skipped,
            )
        )
        return (counted or 0) >= self.settings.notification_email_daily_cap

    async def _caused_too_many(self, event_id: uuid.UUID | None, now: datetime) -> bool:
        """Whether the person behind this event has caused all the emails of their day."""
        if event_id is None:
            return False
        actor = OutboxEvent.payload["actor_id"].astext
        actor_id = await self.session.scalar(select(actor).where(OutboxEvent.id == event_id))
        if actor_id is None or not await self.directory.limits_emails_of(
            self.session, uuid.UUID(actor_id)
        ):
            return False
        midnight = datetime.combine(now.date(), time(), tzinfo=now.tzinfo)
        caused = await self.session.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .join(Notification, Notification.id == NotificationDelivery.notification_id)
            .join(OutboxEvent, OutboxEvent.id == Notification.source_event_id)
            .where(
                actor == actor_id,
                NotificationDelivery.channel == Channel.email,
                NotificationDelivery.created_at >= midnight,
                NotificationDelivery.status != DeliveryStatus.skipped,
            )
        )
        return (caused or 0) >= self.settings.traveler_email_daily_cap

    async def _existing(self, request: NotificationRequest) -> IngestResult | None:
        found = await self.session.scalar(
            select(Notification).where(Notification.idempotency_key == request.idempotency_key)
        )
        if found is None:
            return None
        if request.request_hash is not None and found.request_hash != request.request_hash:
            raise IdempotencyConflict(request.idempotency_key)
        rows = await self.session.execute(
            select(NotificationDelivery.channel, NotificationDelivery.status)
            .where(NotificationDelivery.notification_id == found.id)
            .order_by(NotificationDelivery.channel)
        )
        return IngestResult(found.id, False, [(c, s) for c, s in rows])
