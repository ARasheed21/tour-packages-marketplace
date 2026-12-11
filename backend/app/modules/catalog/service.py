import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.core.slugs import slugify
from app.modules.audit.service import record_audit
from app.modules.catalog.models import CatalogStatus, Category, Destination
from app.modules.catalog.repository import CatalogRepository, T
from app.modules.catalog.schemas import (
    CategoryCreate,
    CategoryUpdate,
    DestinationCreate,
    DestinationUpdate,
)
from app.modules.users.models import User

CatalogItem = Category | Destination
_SLUG_CONSTRAINTS = frozenset({"uq_categories_slug", "uq_destinations_slug"})


def _slug_taken() -> ConflictError:
    return ConflictError("SLUG_TAKEN", "This slug is already in use.")


def _name_taken() -> ConflictError:
    return ConflictError("NAME_TAKEN", "A category with this name already exists.")


class CatalogService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = CatalogRepository(session)

    # --- reads -----------------------------------------------------------------

    async def list_categories(self, status: CatalogStatus | None) -> list[Category]:
        return await self.repo.list(Category, status)

    async def list_destinations(self, status: CatalogStatus | None) -> list[Destination]:
        return await self.repo.list(Destination, status)

    async def get_active_category_by_id(self, item_id: uuid.UUID) -> Category | None:
        item = await self.repo.get(Category, item_id)
        return item if item and item.status is CatalogStatus.active else None

    async def get_active_destination_by_id(self, item_id: uuid.UUID) -> Destination | None:
        item = await self.repo.get(Destination, item_id)
        return item if item and item.status is CatalogStatus.active else None

    # --- writes ----------------------------------------------------------------

    async def create_category(
        self, data: CategoryCreate, actor: User, request: Request | None = None
    ) -> Category:
        if await self.repo.category_name_taken(data.name):
            raise _name_taken()
        item = Category(name=data.name, description=data.description)
        return await self._create(item, data.slug, "category", actor, request)  # type: ignore[return-value]

    async def create_destination(
        self, data: DestinationCreate, actor: User, request: Request | None = None
    ) -> Destination:
        item = Destination(
            name=data.name, country_code=data.country_code, description=data.description
        )
        return await self._create(item, data.slug, "destination", actor, request)  # type: ignore[return-value]

    async def update_category(
        self, item_id: uuid.UUID, data: CategoryUpdate, actor: User, request: Request | None
    ) -> Category:
        item = await self._get_or_404(Category, item_id)
        if data.name is not None and await self.repo.category_name_taken(data.name, item.id):
            raise _name_taken()
        return await self._update(
            item, data.model_dump(exclude_unset=True), "category", actor, request
        )  # type: ignore[return-value]

    async def update_destination(
        self, item_id: uuid.UUID, data: DestinationUpdate, actor: User, request: Request | None
    ) -> Destination:
        item = await self._get_or_404(Destination, item_id)
        changes = data.model_dump(exclude_unset=True)
        return await self._update(item, changes, "destination", actor, request)  # type: ignore[return-value]

    # --- helpers ---------------------------------------------------------------

    async def _get_or_404(self, model: type[T], item_id: uuid.UUID) -> T:
        item = await self.repo.get(model, item_id)
        if item is None:
            raise NotFoundError()
        return item

    async def _create(
        self,
        item: CatalogItem,
        slug: str | None,
        entity: str,
        actor: User,
        request: Request | None,
    ) -> CatalogItem:
        if slug is None:
            try:
                slug = slugify(item.name)
            except ValueError as exc:
                raise UnprocessableError(
                    "INVALID_SLUG", "Cannot derive a slug from this name; provide one."
                ) from exc
        if await self.repo.slug_taken(type(item), slug):
            raise _slug_taken()
        item.slug = slug
        async with self._unique_guard():
            self.session.add(item)
            await self.session.flush()
        await record_audit(
            self.session,
            actor_id=actor.id,
            action=f"{entity}.created",
            entity_type=entity,
            entity_id=item.id,
            metadata={"name": item.name, "slug": item.slug},
            request=request,
        )
        await self.session.commit()
        await self.session.refresh(item)
        return item

    async def _update(
        self,
        item: CatalogItem,
        changes: dict[str, Any],
        entity: str,
        actor: User,
        request: Request | None,
    ) -> CatalogItem:
        slug = changes.get("slug")
        if slug is not None and await self.repo.slug_taken(type(item), slug, item.id):
            raise _slug_taken()
        diff: dict[str, list[Any]] = {}
        for field, new in changes.items():
            old = getattr(item, field)
            if old != new:
                diff[field] = [
                    str(old) if old is not None else None,
                    str(new) if new is not None else None,
                ]
                setattr(item, field, new)
        async with self._unique_guard():
            await self.session.flush()
        if diff:
            await record_audit(
                self.session,
                actor_id=actor.id,
                action=f"{entity}.updated",
                entity_type=entity,
                entity_id=item.id,
                metadata={"changes": diff},
                request=request,
            )
        await self.session.commit()
        await self.session.refresh(item)
        return item

    @asynccontextmanager
    async def _unique_guard(self) -> AsyncIterator[None]:
        """Run a write in a savepoint; a unique violation the pre-checks missed (a concurrent
        writer) becomes the matching 409 and the unit of work is rolled back."""
        try:
            async with self.session.begin_nested():
                yield
        except IntegrityError as exc:
            # Abandon the whole unit of work so no half-applied change stays dirty.
            await self.session.rollback()
            constraint = getattr(exc.orig.__cause__, "constraint_name", None) if exc.orig else None
            if constraint in _SLUG_CONSTRAINTS:
                raise _slug_taken() from exc
            if constraint == "uq_categories_name_lower":
                raise _name_taken() from exc
            raise
