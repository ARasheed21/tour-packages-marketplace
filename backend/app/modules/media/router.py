import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import StringConstraints

from app.contracts.media import MediaStatus, MediaView, Visibility
from app.core.deps import AdminUser, CurrentUser, SessionDep, idempotency_header
from app.core.error_catalog import documents
from app.core.pagination import (
    AdminPage,
    AdminPageInfo,
    PageParamsDep,
    encode_cursor,
    id_from_cursor,
)
from app.gateway import Key, RateLimiterDep, RatePolicy
from app.modules.media.admin import MediaAdminService, MediaFilters
from app.modules.media.context import MediaContext, MediaDep
from app.modules.media.models import Media
from app.modules.media.schemas import (
    AdminMediaOut,
    MediaRemove,
    MediaUsage,
    UploadCreate,
    UploadOut,
)
from app.modules.media.service import (
    MediaService,
    build_view,
    not_found,
    too_large,
    unknown_purpose,
)

router = APIRouter(prefix="/media", tags=["media"])
admin_router = APIRouter(prefix="/admin/media", tags=["admin: media"])


MEDIA_UPLOAD = RatePolicy("media-upload", "30/minute", key=Key.principal)  # starting an upload


async def _limit_uploads(user: CurrentUser, limiter: RateLimiterDep, request: Request) -> None:
    await limiter.hit(MEDIA_UPLOAD, str(user.id), request=request)


@router.post(
    "/uploads",
    responses=documents(
        "MEDIA_WRONG_PURPOSE",
        "MEDIA_TYPE_NOT_ALLOWED",
        "MEDIA_TOO_LARGE",
        "MEDIA_QUOTA_EXCEEDED",
        "MEDIA_STORAGE_FULL",
        "IDEMPOTENCY_CONFLICT",
        "RATE_LIMITED",
    ),
    status_code=status.HTTP_201_CREATED,
    response_model=UploadOut,
    dependencies=[Depends(_limit_uploads)],
)
async def create_upload(
    body: UploadCreate,
    user: CurrentUser,
    session: SessionDep,
    media: MediaDep,
    idempotency_key: Annotated[
        str | None,
        idempotency_header(
            "Optional. Sending the same key again within an hour returns the same item, with "
            "a fresh upload link, instead of a second one."
        ),
    ] = None,
) -> UploadOut:
    """Start an upload. Then send the file as `upload` says, and call complete."""
    item, target = await MediaService(session, media).create_upload(user.id, body, idempotency_key)
    return UploadOut(media_id=item.id, upload=target)


@router.put(
    "/{media_id}/content",
    responses=documents("MEDIA_TOO_LARGE", "MEDIA_SIZE_MISMATCH"),
    status_code=status.HTTP_202_ACCEPTED,
    response_model=MediaView,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def upload_content(
    media_id: uuid.UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    media: MediaDep,
) -> MediaView:
    """Proxy mode only: the file as the raw body. Completes the upload."""
    if media.mode != "proxy":
        raise not_found()
    service = MediaService(session, media)
    item = await service.owned(media_id, user.id)
    spec = media.purposes.get(item.purpose)
    if spec is None:
        raise unknown_purpose(item.purpose)
    await session.commit()  # no connection held while a slow body arrives
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > spec.max_bytes:
            raise too_large(spec)
    item = await service.receive(media_id, user.id, bytes(data))
    return build_view(media, item)


@router.post(
    "/{media_id}/complete",
    responses=documents("MEDIA_NOT_UPLOADED", "MEDIA_SIZE_MISMATCH", "UPSTREAM_UNAVAILABLE"),
    status_code=status.HTTP_202_ACCEPTED,
    response_model=MediaView,
)
async def complete_upload(
    media_id: uuid.UUID, user: CurrentUser, session: SessionDep, media: MediaDep
) -> MediaView:
    """The file is in the bucket: check it and queue it for processing. Poll GET until the
    status is `ready` or `failed`. Calling it again returns the current state."""
    item = await MediaService(session, media).complete(media_id, user.id)
    return build_view(media, item)


@router.get("/{media_id}", response_model=MediaView)
async def get_media_item(
    media_id: uuid.UUID, user: CurrentUser, session: SessionDep, media: MediaDep
) -> MediaView:
    """An item of your own (or one you may see). Links to private files last 10 minutes."""
    return await MediaService(session, media).view(media_id, user.id)


@router.delete(
    "/{media_id}",
    responses=documents("MEDIA_ALREADY_ATTACHED"),
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_media_item(
    media_id: uuid.UUID, user: CurrentUser, session: SessionDep, media: MediaDep
) -> None:
    """Remove an upload that is not in use. Its files are removed by the next cleanup."""
    await MediaService(session, media).delete(media_id, user.id)


# --- admin ---------------------------------------------------------------------


def _admin_out(media: MediaContext, item: Media) -> AdminMediaOut:
    preview = None
    if item.status == MediaStatus.READY and item.visibility == Visibility.PUBLIC:
        sized = [v for v in item.variants.values() if v.get("key")]
        if sized:
            smallest = min(sized, key=lambda v: v.get("w") or 1_000_000)
            preview = media.public.url(smallest["key"])
    return AdminMediaOut(
        id=item.id,
        owner_id=item.owner_id,
        purpose=item.purpose,
        visibility=Visibility(item.visibility),
        status=MediaStatus(item.status),
        content_type=item.content_type,
        size_bytes=item.size_bytes,
        width=item.width,
        height=item.height,
        attached_type=item.attached_type,
        attached_id=item.attached_id,
        error_code=item.error_code,
        preview_url=preview,
        created_at=item.created_at,
    )


_Purpose = Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")]


@admin_router.get("/usage", response_model=MediaUsage)
async def media_usage(_: AdminUser, session: SessionDep, media: MediaDep) -> MediaUsage:
    """Storage used per purpose, against the bucket's free storage."""
    return await MediaAdminService(session, media).usage()


@admin_router.get("", response_model=AdminPage[AdminMediaOut])
async def list_media(
    _: AdminUser,
    session: SessionDep,
    media: MediaDep,
    page: PageParamsDep,
    status: Annotated[
        MediaStatus | None, Query(description="Leave out for every item that is not deleted.")
    ] = None,
    purpose: Annotated[_Purpose | None, Query(description="Such as `tour_photo`.")] = None,
    owner_id: Annotated[uuid.UUID | None, Query(description="A user's id.")] = None,
    attached: Annotated[
        bool | None, Query(description="`true`: in use. `false`: not in use (yet).")
    ] = None,
) -> AdminPage[AdminMediaOut]:
    """Every upload, newest first."""
    filters = MediaFilters(status, purpose, owner_id, attached)
    rows, total = await MediaAdminService(session, media).list_page(
        filters, page.limit, id_from_cursor(page.cursor)
    )
    items = rows[: page.limit]
    more = len(rows) > page.limit
    return AdminPage[AdminMediaOut](
        items=[_admin_out(media, i) for i in items],
        page=AdminPageInfo(
            limit=page.limit,
            next_cursor=encode_cursor({"id": str(items[-1].id)}) if more else None,
            total=total,
        ),
    )


@admin_router.delete(
    "/{media_id}",
    responses=documents("MEDIA_ALREADY_ATTACHED"),
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_media(
    media_id: uuid.UUID, body: MediaRemove, admin: AdminUser, session: SessionDep, media: MediaDep
) -> None:
    """Remove any upload. Where it is used, it disappears (a tour loses the photo). Its files
    go with the next cleanup. Recorded in the audit log as `media.removed`."""
    await MediaAdminService(session, media).remove(media_id, admin.id, body.reason_code)
