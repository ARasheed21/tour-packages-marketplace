import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app import rate_policies
from app.core.clock import utc_now
from app.core.deps import AdminUser, ApprovedProvider, ProviderUser, SessionDep
from app.core.error_catalog import UNAPPROVED, documents
from app.core.pagination import AdminPage, AdminPageInfo, Page, PageInfo, PageParamsDep
from app.gateway import RateLimiterDep, cache_public, rate_limit
from app.modules.media.api import MediaDep
from app.modules.tours.browse import TourBrowser
from app.modules.tours.images import TourImageService
from app.modules.tours.models import TourStatus
from app.modules.tours.moderation import TourModerationService
from app.modules.tours.photos import Photos, build_cards, build_many, build_one
from app.modules.tours.pricing import price_of, with_different_prices
from app.modules.tours.schemas import (
    AdminTourDateUpdate,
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
    TourFeatureOut,
    TourFeaturesChoice,
    TourImageAttach,
    TourImageOut,
    TourOut,
    TourPolicyChoice,
    TourPriceChoice,
    TourRejectRequest,
    TourSearch,
    TourUpdate,
)
from app.modules.tours.service import TourService
from app.modules.tours.states import TourAction
from app.tour_features import FEATURES

public_router = APIRouter(prefix="/tours", tags=["tours"])
features_router = APIRouter(tags=["tours"])
provider_router = APIRouter(prefix="/provider", tags=["provider: tours"])
admin_router = APIRouter(prefix="/admin/tours", tags=["admin: tours"])


@public_router.get(
    "",
    responses=documents("RATE_LIMITED"),
    response_model=Page[TourCardOut],
    dependencies=[rate_limit(rate_policies.SEARCH), cache_public()],
)
async def browse_tours(
    params: Annotated[TourSearch, Query()], session: SessionDep, media: MediaDep
) -> Page[TourCardOut]:
    rows, next_cursor = await TourBrowser(session).search(params)
    items = await build_cards(TourCardOut, session, media, rows)
    different = await with_different_prices(session, [t.id for t in rows], utc_now())
    for item in items:
        item.prices_differ = item.id in different
    return Page[TourCardOut](
        items=items,
        page=PageInfo(limit=params.limit, next_cursor=next_cursor),
    )


@public_router.get("/{tour_id}", response_model=PublicTourOut, dependencies=[cache_public()])
async def get_tour(tour_id: uuid.UUID, session: SessionDep, media: MediaDep) -> PublicTourOut:
    tour = await TourBrowser(session).get(tour_id)
    return PublicTourOut.build(tour, await Photos.with_logo(session, media, tour))


@public_router.get("/{tour_id}/dates", response_model=list[PublicTourDateOut])
async def list_tour_dates(tour_id: uuid.UUID, session: SessionDep) -> list[PublicTourDateOut]:
    tour, items = await TourBrowser(session).upcoming_dates(tour_id)
    return [
        PublicTourDateOut(
            id=i.id,
            date=i.date,
            start_time=i.start_time,
            starts_at=i.starts_at,
            ends_at=i.ends_at,
            time_zone=tour.time_zone or "UTC",
            available_capacity=i.available_capacity,
            price_per_person=price_of(tour, i),
        )
        for i in items
    ]


@features_router.get(
    "/tour-features", response_model=list[TourFeatureOut], dependencies=[cache_public()]
)
async def list_tour_features() -> list[TourFeatureOut]:
    """What providers can confirm about a tour, in the order to show it."""
    return [TourFeatureOut.model_validate(f) for f in FEATURES]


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
    responses=documents(
        *UNAPPROVED,
        "INVALID_CATEGORY",
        "INVALID_DESTINATION",
        "INVALID_TIME_ZONE",
        "TOO_MANY_TOURS",
    ),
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
        *UNAPPROVED,
        "TOUR_NOT_EDITABLE",
        "INVALID_CATEGORY",
        "INVALID_DESTINATION",
        "INVALID_TIME_ZONE",
        "DATE_HAS_BOOKINGS",
        "TIME_NOT_IN_ZONE",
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


@provider_router.put(
    "/tours/{tour_id}/cancellation-policy",
    responses=documents(*UNAPPROVED, "TOUR_NOT_EDITABLE", "CANCELLATION_POLICY_INACTIVE"),
    response_model=TourOut,
)
async def choose_cancellation_policy(
    tour_id: uuid.UUID,
    body: TourPolicyChoice,
    user: ApprovedProvider,
    session: SessionDep,
    media: MediaDep,
) -> TourOut:
    """Choose the cancellation policy that new bookings get. Allowed while the tour is live, and
    without a new approval. Bookings that exist keep their own terms."""
    tour = await TourService(session).choose_policy(user, tour_id, body.policy_id)
    return await build_one(TourOut, session, media, tour)


@provider_router.put(
    "/tours/{tour_id}/price",
    responses=documents(*UNAPPROVED, "TOUR_NOT_EDITABLE"),
    response_model=TourOut,
)
async def set_tour_price(
    tour_id: uuid.UUID,
    body: TourPriceChoice,
    user: ApprovedProvider,
    session: SessionDep,
    media: MediaDep,
) -> TourOut:
    """Change what new bookings cost, on dates without a price of their own. Allowed while the
    tour is live, and without a new approval. Bookings that exist keep their price."""
    tour = await TourService(session).set_price(user, tour_id, body.price_per_person)
    return await build_one(TourOut, session, media, tour)


@provider_router.patch(
    "/tours/{tour_id}/features",
    responses=documents(*UNAPPROVED, "TOUR_NOT_EDITABLE"),
    response_model=TourOut,
)
async def set_tour_features(
    tour_id: uuid.UUID,
    body: TourFeaturesChoice,
    user: ApprovedProvider,
    session: SessionDep,
    media: MediaDep,
) -> TourOut:
    """Answer which features the tour has. Allowed while the tour is live, and without a new
    approval. Travelers see and filter by the ones answered with yes."""
    tour = await TourService(session).set_features(user, tour_id, body.answers)
    return await build_one(TourOut, session, media, tour)


@provider_router.get("/tours/{tour_id}/dates", response_model=list[TourDateOut])
async def list_own_tour_dates(
    tour_id: uuid.UUID, user: ProviderUser, session: SessionDep
) -> list[TourDateOut]:
    tour, items = await TourService(session).list_dates(user, tour_id)
    return [TourDateOut.build(i, tour) for i in items]


@provider_router.post(
    "/tours/{tour_id}/dates",
    responses=documents(
        *UNAPPROVED,
        "TOUR_DATE_EXISTS",
        "TOUR_NOT_EDITABLE",
        "TOUR_TIME_ZONE_MISSING",
        "DATE_IN_PAST",
        "DATE_TOO_FAR",
        "TIME_NOT_IN_ZONE",
    ),
    status_code=status.HTTP_201_CREATED,
    response_model=TourDateOut,
)
async def add_tour_date(
    tour_id: uuid.UUID, body: TourDateCreate, user: ApprovedProvider, session: SessionDep
) -> TourDateOut:
    item, tour = await TourService(session).add_date(user, tour_id, body)
    return TourDateOut.build(item, tour)


@provider_router.patch(
    "/tour-dates/{tour_date_id}",
    responses=documents(
        *UNAPPROVED,
        "CAPACITY_BELOW_RESERVED",
        "TOUR_NOT_EDITABLE",
        "TOUR_DATE_PASSED",
        "DATE_HAS_BOOKINGS",
        "TOUR_TIME_ZONE_MISSING",
        "DATE_IN_PAST",
        "TIME_NOT_IN_ZONE",
    ),
    response_model=TourDateOut,
)
async def update_tour_date(
    tour_date_id: uuid.UUID, body: TourDateUpdate, user: ApprovedProvider, session: SessionDep
) -> TourDateOut:
    item, tour = await TourService(session).update_date(user, tour_date_id, body)
    return TourDateOut.build(item, tour)


async def _limit_uploads(user: ApprovedProvider, limiter: RateLimiterDep, request: Request) -> None:
    await limiter.hit(rate_policies.IMAGE_UPLOAD, str(user.id), request=request)


@provider_router.post(
    "/tours/{tour_id}/images",
    responses=documents(
        *UNAPPROVED,
        "TOO_MANY_IMAGES",
        "TOUR_NOT_EDITABLE",
        "MEDIA_NOT_READY",
        "MEDIA_ALREADY_ATTACHED",
        "MEDIA_WRONG_PURPOSE",
        "RATE_LIMITED",
    ),
    status_code=status.HTTP_201_CREATED,
    response_model=TourImageOut,
    dependencies=[Depends(_limit_uploads)],
)
async def add_tour_image(
    tour_id: uuid.UUID,
    body: TourImageAttach,
    user: ApprovedProvider,
    session: SessionDep,
    media: MediaDep,
) -> TourImageOut:
    """Add a photo: a `media_id` from `POST /media/uploads` (purpose `tour_photo`), once its
    status is `ready`. Sending the same one again returns the same photo."""
    service = TourImageService(session, media)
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


@admin_router.get("/{tour_id}/dates", response_model=list[TourDateOut])
async def list_tour_dates_for_admin(
    tour_id: uuid.UUID, _: AdminUser, session: SessionDep
) -> list[TourDateOut]:
    tour, items = await TourModerationService(session).list_dates(tour_id)
    return [TourDateOut.build(i, tour) for i in items]


@admin_router.patch(
    "/{tour_id}/dates/{tour_date_id}",
    responses=documents("TOUR_DATE_PASSED", "DATE_IN_PAST", "TIME_NOT_IN_ZONE"),
    response_model=TourDateOut,
)
async def move_tour_date(
    tour_id: uuid.UUID,
    tour_date_id: uuid.UUID,
    body: AdminTourDateUpdate,
    admin: AdminUser,
    session: SessionDep,
    request: Request,
) -> TourDateOut:
    """Change when a date starts. Allowed with bookings, unlike for providers; each traveler
    with a pending or accepted booking on the date gets a TourTimeChanged notice."""
    item, tour = await TourModerationService(session).move_date(
        tour_id, tour_date_id, body.start_time, admin, request
    )
    return TourDateOut.build(item, tour)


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
