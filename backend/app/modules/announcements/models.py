import uuid
from typing import Literal, get_args

from sqlalchemy import Enum, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, CreatedAtMixin, UUIDPkMixin

Audience = Literal["all", "travelers", "providers"]


class Announcement(UUIDPkMixin, CreatedAtMixin, Base):
    """What an admin told everyone in an audience. Sent once; it cannot be edited."""

    __tablename__ = "announcements"

    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    audience: Mapped[Audience] = mapped_column(
        Enum(*get_args(Audience), name="announcement_audience")
    )
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
