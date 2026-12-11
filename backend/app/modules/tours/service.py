import secrets
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.core.pagination import PageParams, id_from_cursor, split_page
from app.core.slugs import MAX_SLUG_LENGTH, slugify
from app.modules.catalog.service import CatalogService
from app.modules.tours.models import Tour, TourStatus
from app.modules.tours.repository import TourRepository
from app.modules.tours.schemas import TourCreate, TourUpdate
from app.modules.tours.states import EDITABLE
from app.modules.users.models import User

_SUFFIX_BYTES = 3  # 6 hex characters


def make_slug(title: str) -> str:
    """A readable slug with a random suffix, so equal titles never collide."""
    try:
        base = slugify(title)
    except ValueError:  # no ASCII letters or digits, e.g. an Arabic title
        base = "tour"
    room = MAX_SLUG_LENGTH - _SUFFIX_BYTES * 2 - 1
    return f"{base[:room].rstrip('-')}-{secrets.token_hex(_SUFFIX_BYTES)}"


def provider_id_of(user: User) -> uuid.UUID:
    if user.provider_profile is None:  # every provider user is created with a profile
        raise NotFoundError("Provider profile not found.")
    return user.provider_profile.id


class TourService:
    """A provider managing their own tours."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = TourRepository(session)

    async def create(self, user: User, data: TourCreate) -> Tour:
        values = data.model_dump()
        await self._check_catalog(values)
        tour = Tour(provider_id=provider_id_of(user), slug=make_slug(data.title), **values)
        self.session.add(tour)
        await self.session.commit()
        return await self._reload(tour)

    async def list_own(
        self, user: User, status: TourStatus | None, params: PageParams
    ) -> tuple[list[Tour], str | None]:
        rows = await self.repo.list_page(
            provider_id=provider_id_of(user),
            status=status,
            limit=params.limit,
            before_id=id_from_cursor(params.cursor),
        )
        return split_page(rows, params.limit)

    async def get_own(self, user: User, tour_id: uuid.UUID, *, for_update: bool = False) -> Tour:
        tour = await self.repo.get(tour_id, provider_id=provider_id_of(user), for_update=for_update)
        if tour is None:
            raise NotFoundError("Tour not found.")
        return tour

    async def update(self, user: User, tour_id: uuid.UUID, data: TourUpdate) -> Tour:
        tour = await self._get_editable(user, tour_id)
        values = data.model_dump(exclude_unset=True)
        await self._check_catalog(values)
        if "title" in values and values["title"] != tour.title and tour.published_at is None:
            tour.slug = make_slug(values["title"])
        for field, value in values.items():
            setattr(tour, field, value)
        await self.session.commit()
        return await self._reload(tour)

    async def delete(self, user: User, tour_id: uuid.UUID) -> None:
        tour = await self.get_own(user, tour_id, for_update=True)
        if tour.status is not TourStatus.draft:
            raise ConflictError("TOUR_NOT_DELETABLE", "Only draft tours can be deleted.")
        await self.session.delete(tour)
        await self.session.commit()

    # --- helpers ---------------------------------------------------------------

    async def _get_editable(self, user: User, tour_id: uuid.UUID) -> Tour:
        tour = await self.get_own(user, tour_id, for_update=True)
        if tour.status not in EDITABLE:
            raise ConflictError(
                "TOUR_NOT_EDITABLE",
                f"A tour that is {tour.status.value} cannot be edited.",
                {"status": tour.status.value},
            )
        return tour

    async def _check_catalog(self, values: dict[str, Any]) -> None:
        catalog = CatalogService(self.session)
        category_id, destination_id = values.get("category_id"), values.get("destination_id")
        if category_id and await catalog.get_active_category_by_id(category_id) is None:
            raise UnprocessableError("INVALID_CATEGORY", "This category is not available.")
        if destination_id and await catalog.get_active_destination_by_id(destination_id) is None:
            raise UnprocessableError("INVALID_DESTINATION", "This destination is not available.")

    async def _reload(self, tour: Tour) -> Tour:
        fresh = await self.repo.get(tour.id)
        assert fresh is not None
        return fresh
