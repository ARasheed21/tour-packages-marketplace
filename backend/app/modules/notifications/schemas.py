import uuid
from datetime import datetime

from app.contracts.notifications import Category
from app.core.schemas import ResponseModel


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
