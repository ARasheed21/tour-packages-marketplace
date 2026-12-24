"""The logos of providers, from the media service, looked up once per response."""

import uuid
from collections.abc import Iterable, Mapping
from typing import Self

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.media import api as media_api
from app.modules.users.models import ProviderProfile

PURPOSE = "provider_logo"
TARGET = "provider"


def logo_url(
    views: Mapping[uuid.UUID, media_api.MediaView], media_id: uuid.UUID | None
) -> str | None:
    """Shown small everywhere, so the smallest size there is."""
    view = views.get(media_id) if media_id is not None else None
    if view is None:
        return None
    return view.urls.get("thumb") or next(iter(view.urls.values()), None)


class Logos:
    def __init__(self, views: Mapping[uuid.UUID, media_api.MediaView]) -> None:
        self._views = views

    def url(self, profile: ProviderProfile) -> str | None:
        return logo_url(self._views, profile.logo_media_id)

    @classmethod
    async def of(
        cls,
        session: AsyncSession,
        media: media_api.MediaContext,
        profiles: Iterable[ProviderProfile],
    ) -> Self:
        ids = [p.logo_media_id for p in profiles if p.logo_media_id is not None]
        return cls(await media_api.views(session, media, ids))


async def drop_removed_logo(
    session: AsyncSession, profile_id: uuid.UUID, media_id: uuid.UUID
) -> None:
    """An admin removed a logo through the media service (registered in app/main.py). Takes the
    profile's lock first, as every logo change does."""
    stmt = select(ProviderProfile).where(ProviderProfile.id == profile_id).with_for_update()
    profile = (
        await session.execute(stmt.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if profile is not None and profile.logo_media_id == media_id:
        profile.logo_media_id = None
        await session.flush()
