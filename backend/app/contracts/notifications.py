"""Request contract of the notification service. Stdlib and pydantic only."""

from enum import IntEnum, StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class Channel(StrEnum):
    email = "email"
    in_app = "in_app"
    sms = "sms"
    push = "push"


class Category(StrEnum):
    account = "account"
    bookings = "bookings"
    tours = "tours"
    reviews = "reviews"
    reminders = "reminders"
    announcements = "announcements"


class Priority(IntEnum):
    high = 0
    normal = 1
    low = 2


class RecipientContact(BaseModel):
    user_id: str
    email: str | None
    name: str
    locale: str = "en"


class NotificationRequest(BaseModel):
    recipient_id: str
    type: str
    data: dict[str, Any]
    # One channel only (a direct send), or a subscription rule's narrower list.
    channel: Channel | None = None
    channels: list[Channel] | None = None
    recipient: RecipientContact | None = None
    idempotency_key: str
    source_event_id: UUID | None = None
    request_hash: str | None = None
