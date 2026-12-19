import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field, StrictBool, field_validator

from app.contracts.notifications import Category
from app.core.schemas import RequestModel, ResponseModel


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
