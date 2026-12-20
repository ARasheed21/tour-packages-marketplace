import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.modules.media import api as media_api
from app.modules.settings.service import load_settings
from app.modules.tours.models import Tour, TourImage
from app.modules.tours.photos import PURPOSE
from app.modules.tours.service import TourService
from app.modules.users.models import User


class TourImageService:
    """Photos of a provider's own tours. Every change holds the tour's row lock, then the
    media item's (lock order: tour, then media)."""

    def __init__(self, session: AsyncSession, media: media_api.MediaContext) -> None:
        self.session = session
        self.media = media
        self.tours = TourService(session)

    async def add(
        self, user: User, tour_id: uuid.UUID, media_id: uuid.UUID, alt_text: str | None
    ) -> TourImage:
        """A photo uploaded through the media service (POST /media/uploads)."""
        tour = await self.tours.get_editable(user, tour_id)
        existing = next((i for i in tour.images if i.media_id == media_id), None)
        if existing is not None:  # sent twice: the same photo
            await self.session.commit()
            return existing
        self._check_room(tour, (await load_settings(self.session)).max_images_per_tour)
        await media_api.attach(
            self.session,
            self.media,
            media_id,
            owner_id=user.id,
            purpose=PURPOSE,
            target=("tour", tour_id),
        )
        image = self._new_image(tour, media_id, alt_text)
        await self.session.commit()
        return image

    async def delete(self, user: User, tour_id: uuid.UUID, image_id: uuid.UUID) -> None:
        tour = await self.tours.get_editable(user, tour_id)
        image = next((i for i in tour.images if i.id == image_id), None)
        if image is None:
            raise NotFoundError("Image not found.")
        tour.images.remove(image)
        await self.session.flush()  # the row goes before its media item is let go
        await media_api.detach(self.session, self.media, [image.media_id])
        await self.session.commit()

    async def reorder(
        self, user: User, tour_id: uuid.UUID, image_ids: list[uuid.UUID]
    ) -> list[TourImage]:
        tour = await self.tours.get_editable(user, tour_id)
        by_id = {i.id: i for i in tour.images}
        if len(image_ids) != len(by_id) or set(image_ids) != set(by_id):
            raise UnprocessableError(
                "INVALID_IMAGE_ORDER", "List every image of the tour exactly once."
            )
        for position, image_id in enumerate(image_ids):
            by_id[image_id].sort_order = position
        await self.session.commit()
        return [by_id[i] for i in image_ids]

    def _new_image(self, tour: Tour, media_id: uuid.UUID, alt_text: str | None) -> TourImage:
        image = TourImage(
            tour_id=tour.id,
            media_id=media_id,
            alt_text=alt_text,
            sort_order=max((i.sort_order for i in tour.images), default=-1) + 1,
        )
        self.session.add(image)
        return image

    @staticmethod
    def _check_room(tour: Tour, limit: int) -> None:
        if len(tour.images) >= limit:
            raise ConflictError(
                "TOO_MANY_IMAGES",
                f"A tour can have at most {limit} {'image' if limit == 1 else 'images'}.",
                {"limit": limit},
            )


async def drop_removed_photo(
    session: AsyncSession, tour_id: uuid.UUID, media_id: uuid.UUID
) -> None:
    """An admin removed a tour photo through the media service (registered in app/main.py).
    Takes the tour's lock first, as every photo change does; the tour may be published."""
    await session.execute(select(Tour.id).where(Tour.id == tour_id).with_for_update())
    await session.execute(
        delete(TourImage).where(TourImage.tour_id == tour_id, TourImage.media_id == media_id)
    )
