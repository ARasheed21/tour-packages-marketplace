import uuid
from typing import TypeVar

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import CatalogStatus, Category, Destination

CatalogModel = type[Category] | type[Destination]
T = TypeVar("T", Category, Destination)


class CatalogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list(self, model: type[T], status: CatalogStatus | None) -> list[T]:
        stmt = select(model).order_by(func.lower(model.name), model.id)
        if status is not None:
            stmt = stmt.where(model.status == status)
        return list((await self.session.execute(stmt)).scalars())

    async def get(self, model: type[T], item_id: uuid.UUID) -> T | None:
        return await self.session.get(model, item_id)

    async def slug_taken(
        self, model: CatalogModel, slug: str, exclude_id: uuid.UUID | None = None
    ) -> bool:
        stmt = select(model.id).where(model.slug == slug)
        if exclude_id is not None:
            stmt = stmt.where(model.id != exclude_id)
        return (await self.session.execute(stmt)).first() is not None

    async def category_name_taken(self, name: str, exclude_id: uuid.UUID | None = None) -> bool:
        stmt = select(Category.id).where(func.lower(Category.name) == name.lower())
        if exclude_id is not None:
            stmt = stmt.where(Category.id != exclude_id)
        return (await self.session.execute(stmt)).first() is not None
