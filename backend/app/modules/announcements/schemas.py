import uuid
from typing import Annotated

from pydantic import Field, StringConstraints

from app.core.schemas import RequestModel, ResponseModel
from app.modules.announcements.models import Audience


class AnnouncementCreate(RequestModel):
    """Plain text. It goes to people's inboxes on the site, not to their email."""

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    audience: Annotated[Audience, Field(description="Suspended accounts never get it.")]


class AnnouncementOut(ResponseModel):
    id: uuid.UUID
