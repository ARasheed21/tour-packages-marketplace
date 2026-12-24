import math
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import Field, StrictBool, field_validator

from app.contracts.notifications import Category, Channel
from app.core.logging import mask_email
from app.core.schemas import RequestModel, ResponseModel
from app.modules.notifications.models import (
    AttemptOutcome,
    DeliveryStatus,
    Notification,
    NotificationAttempt,
    NotificationDelivery,
)

MAX_DATA_DEPTH = 10


class NotificationOut(ResponseModel):
    """One item of the caller's inbox."""

    id: uuid.UUID
    type: str
    category: Category
    title: str
    body: str
    link: str | None
    created_at: datetime
    read_at: datetime | None


class UnreadCount(ResponseModel):
    count: int


class PreferenceOut(ResponseModel):
    category: Category
    email: bool
    locked: Annotated[bool, Field(description="Emails of this category cannot be turned off.")]


class Preferences(ResponseModel):
    """Which kinds of notification also come by email. The inbox always has all of them."""

    items: list[PreferenceOut]


class PreferenceIn(RequestModel):
    category: Category
    email: StrictBool


class PreferencesUpdate(RequestModel):
    """Only the categories you send change."""

    items: Annotated[list[PreferenceIn], Field(max_length=len(Category))]

    @field_validator("items")
    @classmethod
    def _each_once(cls, items: list[PreferenceIn]) -> list[PreferenceIn]:
        if len({item.category for item in items}) != len(items):
            raise ValueError("names a category twice")
        return items


# --- admin ---------------------------------------------------------------------


class AdminDeliveryOut(ResponseModel):
    """One channel of one notification. The address is masked and the texts are left out."""

    id: uuid.UUID
    notification_id: uuid.UUID
    recipient_id: str
    type: str
    channel: Channel
    status: DeliveryStatus
    skip_reason: Annotated[
        str | None,
        Field(
            description="`preference_off`, `daily_cap`, `sender_cap` or `no_address`, if skipped."
        ),
    ]
    attempts: int
    provider: str | None
    last_error_code: str | None
    address_masked: str | None
    next_attempt_at: Annotated[
        datetime | None, Field(description="Null when no further attempt is planned.")
    ]
    sent_at: datetime | None
    created_at: datetime

    @classmethod
    def build(cls, delivery: NotificationDelivery, recipient_id: str, type_: str) -> Self:
        waiting = delivery.status in (DeliveryStatus.pending, DeliveryStatus.failed)
        return cls(
            id=delivery.id,
            notification_id=delivery.notification_id,
            recipient_id=recipient_id,
            type=type_,
            channel=delivery.channel,
            status=delivery.status,
            skip_reason=delivery.skip_reason,
            attempts=delivery.attempts,
            provider=delivery.provider,
            last_error_code=delivery.last_error_code,
            address_masked=mask_email(delivery.address) if delivery.address else None,
            next_attempt_at=delivery.next_attempt_at if waiting else None,
            sent_at=delivery.sent_at,
            created_at=delivery.created_at,
        )


class AttemptOut(ResponseModel):
    """One try of one email provider."""

    delivery_id: uuid.UUID
    attempt: int
    provider: str
    outcome: AttemptOutcome
    error_code: str | None
    started_at: datetime
    finished_at: datetime


class AdminNotificationOut(ResponseModel):
    """A notification as its reader sees it, and what happened to each delivery."""

    id: uuid.UUID
    recipient_id: str
    type: str
    category: Category
    title: str
    body: str
    link: str | None
    in_app: bool
    read_at: datetime | None
    source_event_id: uuid.UUID | None
    created_at: datetime
    deliveries: list[AdminDeliveryOut]
    attempts: Annotated[list[AttemptOut], Field(description="Oldest first.")]

    @classmethod
    def build(
        cls,
        n: Notification,
        deliveries: list[NotificationDelivery],
        attempts: list[NotificationAttempt],
    ) -> Self:
        return cls(
            id=n.id,
            recipient_id=n.recipient_id,
            type=n.type,
            category=n.category,
            title=n.title,
            body=n.body,
            link=n.link,
            in_app=n.in_app,
            read_at=n.read_at,
            source_event_id=n.source_event_id,
            created_at=n.created_at,
            deliveries=[AdminDeliveryOut.build(d, n.recipient_id, n.type) for d in deliveries],
            attempts=[AttemptOut.model_validate(a) for a in attempts],
        )


def _storable(data: dict[str, Any]) -> dict[str, Any]:
    """JSON may hold values that PostgreSQL's jsonb refuses. Not recursive: the nesting is the
    caller's."""
    waiting: list[tuple[Any, int]] = [(data, 0)]
    while waiting:
        value, depth = waiting.pop()
        if depth > MAX_DATA_DEPTH:
            raise ValueError("is nested too deeply")
        if isinstance(value, str):
            if "\x00" in value:
                raise ValueError("must not contain NUL characters")
            if any("\ud800" <= c <= "\udfff" for c in value):
                raise ValueError("must be valid Unicode text")
        elif isinstance(value, float) and not math.isfinite(value):
            raise ValueError("must not contain NaN or infinite numbers")
        elif isinstance(value, dict):
            waiting += [(item, depth + 1) for pair in value.items() for item in pair]
        elif isinstance(value, list):
            waiting += [(item, depth + 1) for item in value]
    return data


class DirectNotification(RequestModel):
    recipient_id: Annotated[str, Field(min_length=1, max_length=200, description="A user's id.")]
    type: Annotated[
        str, Field(min_length=1, max_length=80, description='For example "tour_approved".')
    ]
    channel: Annotated[
        Literal[Channel.email, Channel.in_app] | None,
        Field(description="Only this channel. Without it, all channels of the type."),
    ] = None
    data: Annotated[
        dict[str, Any], Field(description="A value for every variable the type's texts use.")
    ]

    @field_validator("data")
    @classmethod
    def _data_storable(cls, data: dict[str, Any]) -> dict[str, Any]:
        return _storable(data)


class DirectDeliveryOut(ResponseModel):
    channel: Channel
    status: DeliveryStatus


class DirectNotificationOut(ResponseModel):
    id: uuid.UUID
    deliveries: list[DirectDeliveryOut]
