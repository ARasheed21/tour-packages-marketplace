"""What admins do with notifications (spec D§10): look, retry, send one directly."""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.contracts.notifications import Channel, NotificationRequest
from app.core.clock import utc_now
from app.core.db import count_rows
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.modules.notifications.models import (
    DeliveryStatus,
    Notification,
    NotificationAttempt,
    NotificationDelivery,
)
from app.modules.notifications.ports import AuditRecorder
from app.modules.notifications.schemas import AdminNotificationOut, DirectNotification
from app.modules.notifications.service import (
    IdempotencyConflict,
    IngestResult,
    NotificationService,
    RecipientNotFound,
    deliverable,
)
from app.modules.notifications.templates import TemplateError, UnknownTemplate

D, N = NotificationDelivery, Notification
Row = tuple[NotificationDelivery, str, str]  # with the notification's recipient_id and type


@dataclass(frozen=True)
class DeliveryFilters:
    status: DeliveryStatus | None = None
    channel: Channel | None = None
    type: str | None = None
    recipient_id: str | None = None
    date_from: date | None = None
    date_to: date | None = None


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(), UTC)


def _filtered(f: DeliveryFilters) -> Select[NotificationDelivery, str, str]:
    stmt = select(D, N.recipient_id, N.type).join(N, N.id == D.notification_id)
    if f.status is not None:
        stmt = stmt.where(D.status == f.status)
    if f.channel is not None:
        stmt = stmt.where(D.channel == f.channel)
    if f.type is not None:
        stmt = stmt.where(N.type == f.type)
    if f.recipient_id is not None:
        stmt = stmt.where(N.recipient_id == f.recipient_id)
    if f.date_from is not None:
        stmt = stmt.where(D.created_at >= _midnight(f.date_from))
    if f.date_to is not None and f.date_to < date.max:
        stmt = stmt.where(D.created_at < _midnight(f.date_to + timedelta(days=1)))
    return stmt


def _request_hash(body: DirectNotification) -> str:
    canonical = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class NotificationAdminService:
    def __init__(self, session: AsyncSession, audit: AuditRecorder) -> None:
        self.session = session
        self.audit = audit

    async def count(self, filters: DeliveryFilters) -> int:
        return await count_rows(self.session, _filtered(filters).with_only_columns(D.id))

    async def list_page(
        self, filters: DeliveryFilters, limit: int, before_id: uuid.UUID | None
    ) -> list[Row]:
        """Newest first, keyset on the delivery's id. Fetches limit + 1."""
        stmt = _filtered(filters).order_by(D.id.desc()).limit(limit + 1)
        if before_id is not None:
            stmt = stmt.where(D.id < before_id)
        return [(d, recipient, type_) for d, recipient, type_ in await self.session.execute(stmt)]

    async def detail(self, notification_id: uuid.UUID) -> AdminNotificationOut:
        found = await self._get(notification_id)
        deliveries = await self.session.scalars(
            select(D)
            .where(D.notification_id == notification_id)
            .order_by(D.id)
            .execution_options(populate_existing=True)
        )
        attempts = await self.session.scalars(
            select(NotificationAttempt)
            .join(D, D.id == NotificationAttempt.delivery_id)
            .where(D.notification_id == notification_id)
            .order_by(NotificationAttempt.started_at, NotificationAttempt.id)
        )
        return AdminNotificationOut.build(found, list(deliveries), list(attempts))

    async def retry(self, notification_id: uuid.UUID, admin_id: uuid.UUID) -> AdminNotificationOut:
        """Queue the failed and dead emails again, with all their attempts back. Their history
        stays. Wakes the worker after the commit."""
        found = await self._get(notification_id)
        stmt = (
            select(D)
            .where(
                D.notification_id == notification_id,
                D.channel == Channel.email,
                D.status.in_((DeliveryStatus.failed, DeliveryStatus.dead)),
                D.address.is_not(None),  # retention removes the address of old ones
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        failed = list(await self.session.scalars(stmt))
        if not failed:
            raise ConflictError(
                "NOTHING_TO_RETRY", "This notification has no failed email that can be sent again."
            )
        for delivery in failed:
            delivery.status = DeliveryStatus.pending
            delivery.attempts = 0
            delivery.next_attempt_at = utc_now()
            delivery.last_error_code = None
        await self.audit(
            self.session,
            AuditEntry(
                actor_id=admin_id,
                action="notification.retried",
                entity_type="notification",
                entity_id=notification_id,
                metadata={"type": found.type},
            ),
        )
        await self._commit_and_wake()
        return await self.detail(notification_id)

    async def send(
        self,
        service: NotificationService,
        body: DirectNotification,
        admin_id: uuid.UUID,
        key: str | None,
    ) -> IngestResult:
        """One notification to one person. The same key and body again give the first one back."""
        try:
            template = service.registry.get(body.type)
        except UnknownTemplate:
            raise UnprocessableError(
                "UNKNOWN_TEMPLATE", "There is no notification of this type."
            ) from None
        if body.channel is not None and body.channel not in deliverable(template):
            raise UnprocessableError(
                "VALIDATION_ERROR",
                "The request is invalid.",
                [{"field": "channel", "reason": "This type is not sent through this channel."}],
            )
        if missing := sorted(template.variables - set(body.data)):
            raise UnprocessableError(
                "TEMPLATE_DATA_INVALID", "The data lacks variables.", {"missing": missing}
            )
        try:
            result = await service.ingest(
                NotificationRequest(
                    recipient_id=body.recipient_id,
                    type=body.type,
                    data=body.data,
                    channel=body.channel,
                    idempotency_key=f"api:{admin_id}:{key or uuid.uuid4()}",
                    request_hash=_request_hash(body),
                )
            )
        except RecipientNotFound:
            raise NotFoundError("Recipient not found.") from None
        except TemplateError as exc:
            raise UnprocessableError(
                "TEMPLATE_DATA_INVALID",
                "The data does not fit the texts of this type.",
                {"part": exc.where},
            ) from None
        except IdempotencyConflict:
            raise ConflictError(
                "IDEMPOTENCY_CONFLICT",
                "This Idempotency-Key was already used for a different notification.",
            ) from None
        if result.created:
            await self.audit(
                self.session,
                AuditEntry(
                    actor_id=admin_id,
                    action="notification.sent",
                    entity_type="notification",
                    entity_id=result.notification_id,
                    metadata={"type": body.type},
                ),
            )
            await self._commit_and_wake()
        return result

    async def _get(self, notification_id: uuid.UUID) -> Notification:
        found = await self.session.get(N, notification_id)
        if found is None:
            raise NotFoundError("Notification not found.")
        return found

    async def _commit_and_wake(self) -> None:
        # The same flag publish() sets: the commit wakes the worker.
        self.session.info["published"] = True
        await self.session.commit()
