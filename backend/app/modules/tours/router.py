import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Query, Request, UploadFile, status
from pydantic import AfterValidator, StringConstraints

from app.core import rate_limit
from app.core.deps import AdminUser, ApprovedProvider, ProviderUser, SessionDep
from app.core.error_catalog import UNAPPROVED, documents
from app.core.pagination import AdminPage, AdminPageInfo, Page, PageInfo, PageParamsDep
from app.core.rate_limit import RateLimiterDep, limit_per_ip
from app.core.schemas import reject_nul
from app.core.storage import StorageDep
from app.modules.bookings.states import cancellation_deadline
from app.modules.settings.service import load_settings
from app.modules.tours.browse import TourBrowser
from app.modules.tours.images import MAX_FILE_BYTES, TourImageService
from app.modules.tours.models import TourStatus
from app.modules.tours.moderation import TourModerationService
from app.modules.tours.schemas import (
    AdminTourOut,
    ImageOrder,
    PublicTourDateOut,
    PublicTourOut,
    TourApproveRequest,
    TourCardOut,
    TourCreate,
    TourDateCreate,
    TourDateOut,
    TourDateUpdate,
    TourImageOut,
    TourOut,
    TourRejectRequest,
    TourSearch,
    TourUpdate,
)
from app.modules.tours.service import TourService
from app.modules.tours.states import TourAction

public_router = APIRouter(prefix="/tours", tags=["tours"])
provider_router = APIRouter(prefix="/provider", tags=["provider: tours"])
admin_router = APIRouter(prefix="/admin/tours", tags=["admin: tours"])


@public_router.get(
    "",
    responses=documents("RATE_LIMITED"),
    response_model=Page[TourCardOut],
    dependencies=[Depends(limit_per_ip(rate_limit.SEARCH, "search"))],
)
async def browse_tours(
    params: Annotated[TourSearch, Query()], session: SessionDep, storage: StorageDep
) -> Page[TourCardOut]:
    rows, next_cursor = await TourBrowser(session).search(params)
    return Page[TourCardOut](
        items=[TourCardOut.build(t, storage) for t in rows],
        page=PageInfo(limit=params.limit, next_cursor=next_cursor),
    )


@public_router.get("/{tour_id}", response_model=PublicTourOut)
async def get_tour(tour_id: uuid.UUID, session: SessionDep, storage: StorageDep) -> PublicTourOut:
    return PublicTourOut.build(await TourBrowser(session).get(tour_id), storage)


@public_router.get("/{tour_id}/dates", response_model=list[PublicTourDateOut])
async def list_tour_dates(tour_id: uuid.UUID, session: SessionDep) -> list[PublicTourDateOut]:
    items = await TourBrowser(session).upcoming_dates(tour_id)
    hours = (await load_settings(session)).cancellation_cutoff_hours
    return [
        PublicTourDateOut(
            id=i.id,
            date=i.date,
            available_capacity=i.available_capacity,
            cancellation_deadline=cancellation_deadline(i.date, hours),
        )
        for i in items
    ]


# --- provider ------------------------------------------------------------------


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


@provider_router.post(
    "/tours",
    responses=documents(*UNAPPROVED, "INVALID_CATEGORY", "INVALID_DESTINATION"),
    status_code=status.HTTP_201_CREATED,
    response_model=TourOut,
)
async def create_tour(
    body: TourCreate, user: ApprovedProvider, session: SessionDep, storage: StorageDep
) -> TourOut:
    return TourOut.build(await TourService(session).create(user, body), storage)


@provider_router.get("/tours/{tour_id}", response_model=TourOut)
async def get_own_tour(
    tour_id: uuid.UUID, user: ProviderUser, session: SessionDep, storage: StorageDep
) -> TourOut:
    return TourOut.build(await TourService(session).get_own(user, tour_id), storage)


@provider_router.patch(
    "/tours/{tour_id}",
    responses=documents(
        *UNAPPROVED, "TOUR_NOT_EDITABLE", "INVALID_CATEGORY", "INVALID_DESTINATION"
    ),
    response_model=TourOut,
)
async def update_tour(
    tour_id: uuid.UUID,
    body: TourUpdate,
    user: ApprovedProvider,
    session: SessionDep,
    storage: StorageDep,
) -> TourOut:
    return TourOut.build(await TourService(session).update(user, tour_id, body), storage)


@provider_router.delete(
    "/tours/{tour_id}",
    responses=documents(*UNAPPROVED, "TOUR_NOT_DELETABLE"),
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_tour(
    tour_id: uuid.UUID, user: ApprovedProvider, session: SessionDep, storage: StorageDep
) -> None:
    await TourService(session).delete(user, tour_id, storage)


@provider_router.get("/tours/{tour_id}/dates", response_model=list[TourDateOut])
async def list_own_tour_dates(
    tour_id: uuid.UUID, user: ProviderUser, session: SessionDep
) -> list[TourDateOut]:
    items = await TourService(session).list_dates(user, tour_id)
    return [TourDateOut.model_validate(i) for i in items]


@provider_router.post(
    "/tours/{tour_id}/dates",
    responses=documents(*UNAPPROVED, "TOUR_DATE_EXISTS", "TOUR_NOT_EDITABLE", "DATE_IN_PAST"),
    status_code=status.HTTP_201_CREATED,
    response_model=TourDateOut,
)
async def add_tour_date(
    tour_id: uuid.UUID, body: TourDateCreate, user: ApprovedProvider, session: SessionDep
) -> TourDateOut:
    return TourDateOut.model_validate(await TourService(session).add_date(user, tour_id, body))


@provider_router.patch(
    "/tour-dates/{tour_date_id}",
    responses=documents(*UNAPPROVED, "CAPACITY_BELOW_RESERVED", "TOUR_NOT_EDITABLE"),
    response_model=TourDateOut,
)
async def update_tour_date(
    tour_date_id: uuid.UUID, body: TourDateUpdate, user: ApprovedProvider, session: SessionDep
) -> TourDateOut:
    item = await TourService(session).update_date(user, tour_date_id, body)
    return TourDateOut.model_validate(item)


async def _limit_uploads(user: ApprovedProvider, limiter: RateLimiterDep) -> None:
    limiter.hit(rate_limit.IMAGE_UPLOAD, "upload", str(user.id))


AltText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=200),
    AfterValidator(reject_nul),
    Form(description="Describes the image for people who cannot see it."),
]


@provider_router.post(
    "/tours/{tour_id}/images",
    responses=documents(
        *UNAPPROVED,
        "TOO_MANY_IMAGES",
        "TOUR_NOT_EDITABLE",
        "UNSUPPORTED_MEDIA_TYPE",
        "IMAGE_TOO_LARGE",
        "RATE_LIMITED",
    ),
    status_code=status.HTTP_201_CREATED,
    response_model=TourImageOut,
    dependencies=[Depends(_limit_uploads)],
)
async def upload_tour_image(
    tour_id: uuid.UUID,
    file: UploadFile,
    user: ApprovedProvider,
    session: SessionDep,
    storage: StorageDep,
    alt_text: AltText = "",
) -> TourImageOut:
    data = await file.read(MAX_FILE_BYTES + 1)
    image = await TourImageService(session, storage).add(user, tour_id, data, alt_text or None)
    return TourImageOut.build(image, storage)


@provider_router.patch(
    "/tours/{tour_id}/images/order",
    responses=documents(*UNAPPROVED, "TOUR_NOT_EDITABLE", "INVALID_IMAGE_ORDER"),
    response_model=list[TourImageOut],
)
async def reorder_tour_images(
    tour_id: uuid.UUID,
    body: ImageOrder,
    user: ApprovedProvider,
    session: SessionDep,
    storage: StorageDep,
) -> list[TourImageOut]:
    images = await TourImageService(session, storage).reorder(user, tour_id, body.image_ids)
    return [TourImageOut.build(i, storage) for i in images]


@provider_router.delete(
    "/tours/{tour_id}/images/{image_id}",
    responses=documents(*UNAPPROVED, "TOUR_NOT_EDITABLE"),
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_tour_image(
    tour_id: uuid.UUID,
    image_id: uuid.UUID,
    user: ApprovedProvider,
    session: SessionDep,
    storage: StorageDep,
) -> None:
    await TourImageService(session, storage).delete(user, tour_id, image_id)


@provider_router.post(
    "/tours/{tour_id}/submit-review",
    responses=documents(
        *UNAPPROVED,
        "INVALID_STATE_TRANSITION",
        "TOUR_INCOMPLETE",
        "INVALID_CATEGORY",
        "INVALID_DESTINATION",
    ),
    response_model=TourOut,
)
async def submit_tour_for_review(
    tour_id: uuid.UUID,
    user: ApprovedProvider,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> TourOut:
    return TourOut.build(await TourService(session).submit(user, tour_id, request), storage)


@provider_router.post(
    "/tours/{tour_id}/unpublish",
    responses=documents(*UNAPPROVED, "INVALID_STATE_TRANSITION"),
    response_model=TourOut,
)
async def unpublish_tour(
    tour_id: uuid.UUID,
    user: ApprovedProvider,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> TourOut:
    return TourOut.build(await TourService(session).unpublish(user, tour_id, request), storage)


# --- admin ---------------------------------------------------------------------


@admin_router.get("", response_model=AdminPage[AdminTourOut])
async def list_tours_for_admin(
    _: AdminUser,
    session: SessionDep,
    storage: StorageDep,
    page: PageParamsDep,
    status: TourStatus | None = None,
    provider_id: uuid.UUID | None = None,
) -> AdminPage[AdminTourOut]:
    service = TourModerationService(session)
    rows, next_cursor, total = await service.list_page(status, provider_id, page)
    return AdminPage[AdminTourOut](
        items=[AdminTourOut.build(t, storage) for t in rows],
        page=AdminPageInfo(limit=page.limit, next_cursor=next_cursor, total=total),
    )


@admin_router.get("/{tour_id}", response_model=AdminTourOut)
async def get_tour_for_admin(
    tour_id: uuid.UUID, _: AdminUser, session: SessionDep, storage: StorageDep
) -> AdminTourOut:
    return AdminTourOut.build(await TourModerationService(session).get(tour_id), storage)


@admin_router.post(
    "/{tour_id}/approve",
    responses=documents("INVALID_STATE_TRANSITION", (409, "PROVIDER_NOT_APPROVED"), "TOUR_CHANGED"),
    response_model=AdminTourOut,
)
async def approve_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
    body: TourApproveRequest | None = None,
) -> AdminTourOut:
    seen = body.submitted_at if body else None
    tour = await TourModerationService(session).approve(tour_id, admin, request, seen)
    return AdminTourOut.build(tour, storage)


@admin_router.post(
    "/{tour_id}/reject",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=AdminTourOut,
)
async def reject_tour(
    tour_id: uuid.UUID,
    body: TourRejectRequest,
    admin: AdminUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).act(
        tour_id, TourAction.reject, admin, request, reason=body.reason
    )
    return AdminTourOut.build(tour, storage)


@admin_router.post(
    "/{tour_id}/hide", responses=documents("INVALID_STATE_TRANSITION"), response_model=AdminTourOut
)
async def hide_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).act(tour_id, TourAction.hide, admin, request)
    return AdminTourOut.build(tour, storage)


@admin_router.post(
    "/{tour_id}/restore",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=AdminTourOut,
)
async def restore_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).act(tour_id, TourAction.restore, admin, request)
    return AdminTourOut.build(tour, storage)


@admin_router.post(
    "/{tour_id}/archive",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=AdminTourOut,
)
async def archive_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).act(tour_id, TourAction.archive, admin, request)
    return AdminTourOut.build(tour, storage)


@admin_router.post(
    "/{tour_id}/feature", responses=documents("TOUR_NOT_PUBLISHED"), response_model=AdminTourOut
)
async def feature_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).set_featured(tour_id, True, admin, request)
    return AdminTourOut.build(tour, storage)


@admin_router.post(
    "/{tour_id}/unfeature", responses=documents("TOUR_NOT_PUBLISHED"), response_model=AdminTourOut
)
async def unfeature_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).set_featured(tour_id, False, admin, request)
    return AdminTourOut.build(tour, storage)
