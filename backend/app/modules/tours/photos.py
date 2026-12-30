"""The URLs of tour photos, from the media service, looked up once per response."""

import uuid
from collections.abc import Iterable, Mapping
from typing import Protocol, Self

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.media import api as media_api
from app.modules.providers.logos import logo_url
from app.modules.tours.models import Tour, TourImage
from app.modules.users.models import ProviderProfile

PURPOSE = "tour_photo"


class Photos:
    def __init__(self, views: Mapping[uuid.UUID, media_api.MediaView]) -> None:
        self._views = views

    def urls(self, image: TourImage) -> dict[str, str]:
        view = self._views.get(image.media_id)
        return dict(view.urls) if view is not None else {}

    def logo_url(self, provider: ProviderProfile) -> str | None:
        return logo_url(self._views, provider.logo_media_id)

    @classmethod
    async def of_images(
        cls, session: AsyncSession, media: media_api.MediaContext, images: Iterable[TourImage]
    ) -> Self:
        ids = [i.media_id for i in images]
        return cls(await media_api.views(session, media, ids))

    @classmethod
    async def of_tours(
        cls, session: AsyncSession, media: media_api.MediaContext, tours: Iterable[Tour]
    ) -> Self:
        return await cls.of_images(session, media, (i for t in tours for i in t.images))

    @classmethod
    async def of_covers(
        cls, session: AsyncSession, media: media_api.MediaContext, tours: Iterable[Tour]
    ) -> Self:
        """Only the first photo of each tour, which is all that a card shows."""
        return await cls.of_images(session, media, (i for t in tours for i in t.images[:1]))

    @classmethod
    async def with_logo(
        cls, session: AsyncSession, media: media_api.MediaContext, tour: Tour
    ) -> Self:
        """The photos of one tour and the logo of its provider."""
        ids = [i.media_id for i in tour.images]
        if tour.provider.logo_media_id is not None:
            ids.append(tour.provider.logo_media_id)
        return cls(await media_api.views(session, media, ids))


class _Built(Protocol):
    @classmethod
    def build(cls, tour: Tour, photos: Photos) -> Self: ...


async def build_one[B: _Built](
    model: type[B], session: AsyncSession, media: media_api.MediaContext, tour: Tour
) -> B:
    return model.build(tour, await Photos.of_tours(session, media, [tour]))


async def build_many[B: _Built](
    model: type[B], session: AsyncSession, media: media_api.MediaContext, tours: list[Tour]
) -> list[B]:
    photos = await Photos.of_tours(session, media, tours)
    return [model.build(t, photos) for t in tours]


async def build_cards[B: _Built](
    model: type[B], session: AsyncSession, media: media_api.MediaContext, tours: list[Tour]
) -> list[B]:
    """For a model that shows no photo but the cover."""
    photos = await Photos.of_covers(session, media, tours)
    return [model.build(t, photos) for t in tours]
