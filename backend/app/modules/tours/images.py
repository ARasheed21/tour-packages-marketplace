import secrets
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ConflictError, NotFoundError, UnprocessableError
from app.core.images import process_upload
from app.core.storage import Storage, delete_files
from app.modules.settings.service import load_settings
from app.modules.tours.models import Tour, TourImage
from app.modules.tours.service import TourService
from app.modules.users.models import User

MAX_FILE_BYTES = 5 * 1_048_576


class TourImageService:
    """Images of a provider's own tours. Every change holds the tour's row lock."""

    def __init__(self, session: AsyncSession, storage: Storage) -> None:
        self.session = session
        self.storage = storage
        self.tours = TourService(session)

    async def add(
        self, user: User, tour_id: uuid.UUID, data: bytes, alt_text: str | None
    ) -> TourImage:
        # Check before the slow decoding and saving, then again under the lock.
        limit = (await load_settings(self.session)).max_images_per_tour
        self._check_room(await self.tours.get_editable(user, tour_id, for_update=False), limit)
        if len(data) > MAX_FILE_BYTES:
            raise AppError("PAYLOAD_TOO_LARGE", "The image is larger than 5 MB.", 413)
        await self.session.commit()  # give the connection back while the image is decoded and saved
        processed = await process_upload(data)
        key = f"tours/{tour_id}/{secrets.token_hex(16)}.webp"
        await self.storage.save(key, processed)
        try:
            tour = await self.tours.get_editable(user, tour_id)
            self._check_room(tour, limit)
            image = TourImage(
                tour_id=tour_id,
                storage_key=key,
                alt_text=alt_text,
                sort_order=max((i.sort_order for i in tour.images), default=-1) + 1,
            )
            self.session.add(image)
            await self.session.commit()
        except Exception:
            await self.session.rollback()  # not holding the lock while the file is removed
            await delete_files(self.storage, [key])
            raise
        return image

    async def delete(self, user: User, tour_id: uuid.UUID, image_id: uuid.UUID) -> None:
        tour = await self.tours.get_editable(user, tour_id)
        image = next((i for i in tour.images if i.id == image_id), None)
        if image is None:
            raise NotFoundError("Image not found.")
        key = image.storage_key
        tour.images.remove(image)
        await self.session.commit()
        await delete_files(self.storage, [key])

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

    @staticmethod
    def _check_room(tour: Tour, limit: int) -> None:
        if len(tour.images) >= limit:
            raise ConflictError(
                "TOO_MANY_IMAGES",
                f"A tour can have at most {limit} {'image' if limit == 1 else 'images'}.",
                {"limit": limit},
            )
