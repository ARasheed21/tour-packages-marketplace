import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import AfterValidator, StringConstraints, TypeAdapter, ValidationError
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.core import rate_limit
from app.core.deps import AdminUser, ApprovedProvider, ProviderUser, SessionDep
from app.core.error_catalog import UNAPPROVED, documents
from app.core.pagination import AdminPage, AdminPageInfo, Page, PageInfo, PageParamsDep
from app.core.rate_limit import RateLimiterDep, limit_per_ip
from app.core.schemas import reject_nul
from app.modules.bookings.states import cancellation_deadline
from app.modules.media.api import MediaDep
from app.modules.settings.service import load_settings
from app.modules.tours.browse import TourBrowser
from app.modules.tours.images import MAX_FILE_BYTES, TourImageService
from app.modules.tours.models import TourStatus
from app.modules.tours.moderation import TourModerationService
from app.modules.tours.photos import Photos, build_many, build_one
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
    TourImageAttach,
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
    params: Annotated[TourSearch, Query()], session: SessionDep, media: MediaDep
) -> Page[TourCardOut]:
    rows, next_cursor = await TourBrowser(session).search(params)
    return Page[TourCardOut](
        items=await build_many(TourCardOut, session, media, rows),
        page=PageInfo(limit=params.limit, next_cursor=next_cursor),
    )


@public_router.get("/{tour_id}", response_model=PublicTourOut)
async def get_tour(tour_id: uuid.UUID, session: SessionDep, media: MediaDep) -> PublicTourOut:
    tour = await TourBrowser(session).get(tour_id)
    return await build_one(PublicTourOut, session, media, tour)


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
    media: MediaDep,
    page: PageParamsDep,
    status: TourStatus | None = None,
) -> Page[TourOut]:
    rows, next_cursor = await TourService(session).list_own(user, status, page)
    return Page[TourOut](
        items=await build_many(TourOut, session, media, rows),
        page=PageInfo(limit=page.limit, next_cursor=next_cursor),
    )


@provider_router.post(
    "/tours",
    responses=documents(*UNAPPROVED, "INVALID_CATEGORY", "INVALID_DESTINATION"),
    status_code=status.HTTP_201_CREATED,
    response_model=TourOut,
)
async def create_tour(
    body: TourCreate, user: ApprovedProvider, session: SessionDep, media: MediaDep
) -> TourOut:
    tour = await TourService(session).create(user, body)
    return await build_one(TourOut, session, media, tour)


@provider_router.get("/tours/{tour_id}", response_model=TourOut)
async def get_own_tour(
    tour_id: uuid.UUID, user: ProviderUser, session: SessionDep, media: MediaDep
) -> TourOut:
    return await build_one(
        TourOut, session, media, await TourService(session).get_own(user, tour_id)
    )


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
    media: MediaDep,
) -> TourOut:
    return await build_one(
        TourOut, session, media, await TourService(session).update(user, tour_id, body)
    )


@provider_router.delete(
    "/tours/{tour_id}",
    responses=documents(*UNAPPROVED, "TOUR_NOT_DELETABLE"),
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_tour(
    tour_id: uuid.UUID, user: ApprovedProvider, session: SessionDep, media: MediaDep
) -> None:
    await TourService(session).delete(user, tour_id, media)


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
]
_alt_text = TypeAdapter(AltText)

_IMAGE_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {"schema": TourImageAttach.model_json_schema()},
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "alt_text": {
                            "type": "string",
                            "maxLength": 200,
                            "description": "Describes the image for people who cannot see it.",
                        },
                    },
                },
            },
        },
    }
}


def _invalid(field: str, error: str) -> RequestValidationError:
    return RequestValidationError([{"loc": ("body", field), "msg": error, "type": "value_error"}])


async def _json_body(request: Request) -> TourImageAttach:
    try:
        return TourImageAttach.model_validate_json(await request.body())
    except ValidationError as exc:
        errors = [{**e, "loc": ("body", *e["loc"])} for e in exc.errors(include_url=False)]
        raise RequestValidationError(errors) from None


async def _form_body(request: Request) -> tuple[bytes, str]:
    form = await request.form(max_files=1, max_fields=10)  # a broken form answers 400
    file, alt_text = form.get("file"), form.get("alt_text", "")
    if not isinstance(file, StarletteUploadFile):
        raise _invalid("file", "Field required")
    if not isinstance(alt_text, str):
        raise _invalid("alt_text", "Input should be a valid string")
    try:
        alt_text = _alt_text.validate_python(alt_text)
    except ValidationError as exc:
        raise _invalid("alt_text", exc.errors()[0]["msg"]) from None
    return await file.read(MAX_FILE_BYTES + 1), alt_text


@provider_router.post(
    "/tours/{tour_id}/images",
    responses=documents(
        *UNAPPROVED,
        "TOO_MANY_IMAGES",
        "TOUR_NOT_EDITABLE",
        "UNSUPPORTED_MEDIA_TYPE",
        "IMAGE_TOO_LARGE",
        "MEDIA_NOT_READY",
        "MEDIA_ALREADY_ATTACHED",
        "MEDIA_WRONG_PURPOSE",
        "RATE_LIMITED",
    ),
    status_code=status.HTTP_201_CREATED,
    response_model=TourImageOut,
    dependencies=[Depends(_limit_uploads)],
    openapi_extra=_IMAGE_BODY,
)
async def add_tour_image(
    tour_id: uuid.UUID,
    request: Request,
    user: ApprovedProvider,
    session: SessionDep,
    media: MediaDep,
) -> TourImageOut:
    """Add a photo. JSON: a `media_id` from `POST /media/uploads` (purpose `tour_photo`), once
    its status is `ready`. Multipart (`file`, up to 5 MB, processed right away): the old way,
    removed in a later release."""
    service = TourImageService(session, media)
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        data, alt_text = await _form_body(request)
        image = await service.upload(user, tour_id, data, alt_text or None)
    else:
        body = await _json_body(request)
        image = await service.add(user, tour_id, body.media_id, body.alt_text or None)
    return TourImageOut.build(image, await Photos.of_images(session, media, [image]))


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
    media: MediaDep,
) -> list[TourImageOut]:
    images = await TourImageService(session, media).reorder(user, tour_id, body.image_ids)
    photos = await Photos.of_images(session, media, images)
    return [TourImageOut.build(i, photos) for i in images]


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
    media: MediaDep,
) -> None:
    await TourImageService(session, media).delete(user, tour_id, image_id)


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
    media: MediaDep,
    request: Request,
) -> TourOut:
    return await build_one(
        TourOut, session, media, await TourService(session).submit(user, tour_id, request)
    )


@provider_router.post(
    "/tours/{tour_id}/unpublish",
    responses=documents(*UNAPPROVED, "INVALID_STATE_TRANSITION"),
    response_model=TourOut,
)
async def unpublish_tour(
    tour_id: uuid.UUID,
    user: ApprovedProvider,
    session: SessionDep,
    media: MediaDep,
    request: Request,
) -> TourOut:
    return await build_one(
        TourOut, session, media, await TourService(session).unpublish(user, tour_id, request)
    )


# --- admin ---------------------------------------------------------------------


@admin_router.get("", response_model=AdminPage[AdminTourOut])
async def list_tours_for_admin(
    _: AdminUser,
    session: SessionDep,
    media: MediaDep,
    page: PageParamsDep,
    status: TourStatus | None = None,
    provider_id: uuid.UUID | None = None,
) -> AdminPage[AdminTourOut]:
    service = TourModerationService(session)
    rows, next_cursor, total = await service.list_page(status, provider_id, page)
    return AdminPage[AdminTourOut](
        items=await build_many(AdminTourOut, session, media, rows),
        page=AdminPageInfo(limit=page.limit, next_cursor=next_cursor, total=total),
    )


@admin_router.get("/{tour_id}", response_model=AdminTourOut)
async def get_tour_for_admin(
    tour_id: uuid.UUID, _: AdminUser, session: SessionDep, media: MediaDep
) -> AdminTourOut:
    return await build_one(
        AdminTourOut, session, media, await TourModerationService(session).get(tour_id)
    )


@admin_router.post(
    "/{tour_id}/approve",
    responses=documents("INVALID_STATE_TRANSITION", (409, "PROVIDER_NOT_APPROVED"), "TOUR_CHANGED"),
    response_model=AdminTourOut,
)
async def approve_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    media: MediaDep,
    request: Request,
    body: TourApproveRequest | None = None,
) -> AdminTourOut:
    seen = body.submitted_at if body else None
    tour = await TourModerationService(session).approve(tour_id, admin, request, seen)
    return await build_one(AdminTourOut, session, media, tour)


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
    media: MediaDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).act(
        tour_id, TourAction.reject, admin, request, reason=body.reason
    )
    return await build_one(AdminTourOut, session, media, tour)


@admin_router.post(
    "/{tour_id}/hide", responses=documents("INVALID_STATE_TRANSITION"), response_model=AdminTourOut
)
async def hide_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    media: MediaDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).act(tour_id, TourAction.hide, admin, request)
    return await build_one(AdminTourOut, session, media, tour)


@admin_router.post(
    "/{tour_id}/restore",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=AdminTourOut,
)
async def restore_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    media: MediaDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).act(tour_id, TourAction.restore, admin, request)
    return await build_one(AdminTourOut, session, media, tour)


@admin_router.post(
    "/{tour_id}/archive",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=AdminTourOut,
)
async def archive_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    media: MediaDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).act(tour_id, TourAction.archive, admin, request)
    return await build_one(AdminTourOut, session, media, tour)


@admin_router.post(
    "/{tour_id}/feature", responses=documents("TOUR_NOT_PUBLISHED"), response_model=AdminTourOut
)
async def feature_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    media: MediaDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).set_featured(tour_id, True, admin, request)
    return await build_one(AdminTourOut, session, media, tour)


@admin_router.post(
    "/{tour_id}/unfeature", responses=documents("TOUR_NOT_PUBLISHED"), response_model=AdminTourOut
)
async def unfeature_tour(
    tour_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    media: MediaDep,
    request: Request,
) -> AdminTourOut:
    tour = await TourModerationService(session).set_featured(tour_id, False, admin, request)
    return await build_one(AdminTourOut, session, media, tour)
