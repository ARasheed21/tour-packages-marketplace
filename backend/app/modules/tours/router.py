import uuid

from fastapi import APIRouter, status

from app.core.deps import ApprovedProvider, ProviderUser, SessionDep
from app.core.pagination import Page, PageInfo, PageParamsDep
from app.core.storage import StorageDep
from app.modules.tours.models import TourStatus
from app.modules.tours.schemas import TourCreate, TourOut, TourUpdate
from app.modules.tours.service import TourService

provider_router = APIRouter(prefix="/provider", tags=["provider: tours"])


@provider_router.get("/tours", response_model=Page[TourOut])
async def list_own_tours(
    user: ProviderUser,
    session: SessionDep,
    storage: StorageDep,
    page: PageParamsDep,
    status: TourStatus | None = None,
) -> Page[TourOut]:
    rows, next_cursor = await TourService(session).list_own(user, status, page)
    return Page[TourOut](
        items=[TourOut.build(t, storage) for t in rows],
        page=PageInfo(limit=page.limit, next_cursor=next_cursor),
    )


@provider_router.post("/tours", status_code=status.HTTP_201_CREATED, response_model=TourOut)
async def create_tour(
    body: TourCreate, user: ApprovedProvider, session: SessionDep, storage: StorageDep
) -> TourOut:
    return TourOut.build(await TourService(session).create(user, body), storage)


@provider_router.get("/tours/{tour_id}", response_model=TourOut)
async def get_own_tour(
    tour_id: uuid.UUID, user: ProviderUser, session: SessionDep, storage: StorageDep
) -> TourOut:
    return TourOut.build(await TourService(session).get_own(user, tour_id), storage)


@provider_router.patch("/tours/{tour_id}", response_model=TourOut)
async def update_tour(
    tour_id: uuid.UUID,
    body: TourUpdate,
    user: ApprovedProvider,
    session: SessionDep,
    storage: StorageDep,
) -> TourOut:
    return TourOut.build(await TourService(session).update(user, tour_id, body), storage)


@provider_router.delete("/tours/{tour_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tour(tour_id: uuid.UUID, user: ApprovedProvider, session: SessionDep) -> None:
    await TourService(session).delete(user, tour_id)
