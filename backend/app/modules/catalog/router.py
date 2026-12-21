import uuid

from fastapi import APIRouter, Request, status

from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.gateway import cache_public
from app.modules.catalog.models import CatalogStatus
from app.modules.catalog.schemas import (
    CategoryCreate,
    CategoryOut,
    CategoryUpdate,
    DestinationCreate,
    DestinationOut,
    DestinationUpdate,
)
from app.modules.catalog.service import CatalogService

public_router = APIRouter(tags=["catalog"])
admin_router = APIRouter(prefix="/admin", tags=["admin: catalog"])


@public_router.get("/categories", response_model=list[CategoryOut], dependencies=[cache_public()])
async def list_categories(session: SessionDep) -> list[CategoryOut]:
    items = await CatalogService(session).list_categories(CatalogStatus.active)
    return [CategoryOut.model_validate(i) for i in items]


@public_router.get(
    "/destinations", response_model=list[DestinationOut], dependencies=[cache_public()]
)
async def list_destinations(session: SessionDep) -> list[DestinationOut]:
    items = await CatalogService(session).list_destinations(CatalogStatus.active)
    return [DestinationOut.model_validate(i) for i in items]


@admin_router.get("/categories", response_model=list[CategoryOut])
async def admin_list_categories(
    _: AdminUser, session: SessionDep, status: CatalogStatus | None = None
) -> list[CategoryOut]:
    items = await CatalogService(session).list_categories(status)
    return [CategoryOut.model_validate(i) for i in items]


@admin_router.post(
    "/categories",
    responses=documents("NAME_TAKEN", "SLUG_TAKEN", "INVALID_SLUG"),
    status_code=status.HTTP_201_CREATED,
    response_model=CategoryOut,
)
async def create_category(
    body: CategoryCreate, admin: AdminUser, session: SessionDep, request: Request
) -> CategoryOut:
    item = await CatalogService(session).create_category(body, admin, request)
    return CategoryOut.model_validate(item)


@admin_router.patch(
    "/categories/{category_id}",
    responses=documents("NAME_TAKEN", "SLUG_TAKEN"),
    response_model=CategoryOut,
)
async def update_category(
    category_id: uuid.UUID,
    body: CategoryUpdate,
    admin: AdminUser,
    session: SessionDep,
    request: Request,
) -> CategoryOut:
    item = await CatalogService(session).update_category(category_id, body, admin, request)
    return CategoryOut.model_validate(item)


@admin_router.get("/destinations", response_model=list[DestinationOut])
async def admin_list_destinations(
    _: AdminUser, session: SessionDep, status: CatalogStatus | None = None
) -> list[DestinationOut]:
    items = await CatalogService(session).list_destinations(status)
    return [DestinationOut.model_validate(i) for i in items]


@admin_router.post(
    "/destinations",
    responses=documents("SLUG_TAKEN", "INVALID_SLUG"),
    status_code=status.HTTP_201_CREATED,
    response_model=DestinationOut,
)
async def create_destination(
    body: DestinationCreate, admin: AdminUser, session: SessionDep, request: Request
) -> DestinationOut:
    item = await CatalogService(session).create_destination(body, admin, request)
    return DestinationOut.model_validate(item)


@admin_router.patch(
    "/destinations/{destination_id}",
    responses=documents("SLUG_TAKEN"),
    response_model=DestinationOut,
)
async def update_destination(
    destination_id: uuid.UUID,
    body: DestinationUpdate,
    admin: AdminUser,
    session: SessionDep,
    request: Request,
) -> DestinationOut:
    item = await CatalogService(session).update_destination(destination_id, body, admin, request)
    return DestinationOut.model_validate(item)
