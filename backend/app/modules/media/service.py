"""Uploads: create, receive (proxy mode), complete, view and delete (M§8, M§9.1)."""

import asyncio
import hashlib
import re
import unicodedata
import uuid
from contextlib import suppress
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import ColumnElement, case, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.contracts.media import MediaStatus, MediaView, PurposeSpec, Visibility
from app.core.errors import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnprocessableError,
)
from app.core.images import make_variants_async
from app.core.storage import IMMUTABLE, ObjectInfo, PresignedUpload, delete_files, is_down
from app.gateway import UpstreamUnavailable
from app.modules.media.context import (
    FORM_USABLE,
    IDEMPOTENCY_WINDOW,
    MAX_ATTEMPTS,
    PENDING_TTL,
    PRIVATE_LINK_TTL,
    UPLOAD_LINK_TTL,
    MediaContext,
)
from app.modules.media.models import Media
from app.modules.media.ports import Item
from app.modules.media.schemas import UploadCreate, UploadTarget

# The last part of the storage is kept for the uploads without a quota, which only admins make.
BUDGET_SHARE = 0.9
# How long somebody waits for the storage to say that their file has arrived.
STORAGE_SECONDS = 8


log = structlog.get_logger()


def not_found() -> NotFoundError:
    return NotFoundError("Media not found.")


def unknown_purpose(name: str) -> AppError:
    return UnprocessableError("MEDIA_WRONG_PURPOSE", f"There is no upload purpose '{name}'.")


def type_not_allowed(spec: PurposeSpec) -> AppError:
    allowed = ", ".join(sorted(spec.content_types))
    return AppError(
        "MEDIA_TYPE_NOT_ALLOWED",
        f"This kind of upload takes only {allowed}.",
        415,
        {"allowed": sorted(spec.content_types)},
    )


def too_large(spec: PurposeSpec) -> AppError:
    return AppError(
        "MEDIA_TOO_LARGE",
        f"The file is larger than {spec.max_bytes // 1_048_576} MB.",
        413,
        {"max_bytes": spec.max_bytes},
    )


def clean_filename(name: str) -> str:
    """The last part of a path, without control characters, at most 120 characters."""
    name = unicodedata.normalize("NFC", re.split(r"[\\/]", name)[-1])
    name = "".join(c for c in name if c.isprintable()).strip(" .") or "file"
    return name[-120:]


def variant_key(media_id: uuid.UUID, name: str, data: bytes, extension: str) -> str:
    """Never reused, so the file can be cached for a year: the hash changes with the bytes."""
    digest = hashlib.sha256(data).hexdigest()[:8]
    if name == "file":
        return f"d/{media_id}/{digest}.{extension}"
    return f"m/{media_id}/{name}-{digest}.{extension}"


def _taken(now: datetime) -> ColumnElement[int]:
    """The storage an item takes, or may still take. While its upload form can be used again,
    that is the size that was announced, also once the smaller versions are made."""
    announced = func.coalesce(Media.declared_size, 0)
    stored = func.coalesce(Media.size_bytes, Media.declared_size, 0)
    size = case(
        (Media.created_at > now - FORM_USABLE, func.greatest(announced, stored)), else_=stored
    )
    # Deleted items count until the cleanup job has removed their files, and with them the row.
    has_files = or_(Media.status != MediaStatus.FAILED, Media.raw_key.is_not(None))
    return func.coalesce(func.sum(size).filter(has_files), 0)


def file_keys(item: Media) -> list[str]:
    """Every file of an item, raw upload first."""
    keys = [item.raw_key] if item.raw_key else []
    return keys + [v["key"] for v in item.variants.values() if v.get("key")]


def build_view(ctx: MediaContext, item: Media) -> MediaView:
    urls: dict[str, str] = {}
    if item.status == MediaStatus.READY:
        store = ctx.store(item.visibility)
        # Smallest first, as a srcset lists them.
        ordered = sorted(item.variants.items(), key=lambda kv: kv[1].get("w") or 0)
        for name, variant in ordered:
            if item.visibility == Visibility.PUBLIC:
                urls[name] = store.url(variant["key"])
            else:
                filename = item.filename if name == "file" else None
                urls[name] = store.presign_get(variant["key"], PRIVATE_LINK_TTL, filename)
    return MediaView(
        id=item.id,
        purpose=item.purpose,
        status=MediaStatus(item.status),
        content_type=item.content_type,
        size_bytes=item.size_bytes,
        width=item.width,
        height=item.height,
        urls=urls,
        error_code=item.error_code,
        attached=item.attached_type is not None,
    )


def as_item(item: Media) -> Item:
    return Item(item.id, item.owner_id, item.purpose, item.attached_type, item.attached_id)


class MediaService:
    def __init__(self, session: AsyncSession, ctx: MediaContext) -> None:
        self.session = session
        self.ctx = ctx

    # --- create ------------------------------------------------------------------------

    async def create_upload(
        self, owner_id: uuid.UUID, body: UploadCreate, idempotency_key: str | None
    ) -> tuple[Media, UploadTarget]:
        spec = self.ctx.purposes.get(body.purpose)
        if spec is None:
            raise unknown_purpose(body.purpose)
        if not await self.ctx.access.may_upload(self.session, owner_id, spec.name):
            raise ForbiddenError(message="Your account may not upload files of this kind.")
        if body.content_type not in spec.content_types:
            raise type_not_allowed(spec)
        if body.size_bytes > spec.max_bytes:
            raise too_large(spec)
        now = self.ctx.clock()
        if idempotency_key is not None:
            earlier = await self._by_key(owner_id, idempotency_key, now, body)
            if earlier is not None:
                return earlier, self._target(earlier, spec, now)
        # One owner's creates one after another, so two at once cannot both slip under the quota.
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": f"media-quota:{owner_id}"},
        )
        await self._check_quota(owner_id, spec, body.size_bytes, now)
        media_id = uuid7()
        item = Media(
            id=media_id,
            owner_id=owner_id,
            purpose=spec.name,
            visibility=spec.visibility,
            status=MediaStatus.PENDING,
            idempotency_key=idempotency_key,
            filename=clean_filename(body.filename),
            declared_type=body.content_type,
            declared_size=body.size_bytes,
            raw_key=f"raw/{media_id}",
            expires_at=now + PENDING_TTL,
        )
        self.session.add(item)
        try:
            await self.session.commit()
        except IntegrityError:  # the same key, sent twice at once
            await self.session.rollback()
            if idempotency_key is None:
                raise
            earlier = await self._by_key(owner_id, idempotency_key, now, body)
            if earlier is None:
                raise
            return earlier, self._target(earlier, spec, now)
        return item, self._target(item, spec, now)

    async def _by_key(
        self, owner_id: uuid.UUID, key: str, now: datetime, body: UploadCreate
    ) -> Media | None:
        stmt = select(Media).where(Media.owner_id == owner_id, Media.idempotency_key == key)
        earlier = (await self.session.execute(stmt)).scalar_one_or_none()
        if earlier is None:
            return None
        if earlier.created_at < now - IDEMPOTENCY_WINDOW:
            # Too old to be a retry: the key is free again.
            earlier.idempotency_key = None
            await self.session.flush()
            return None
        same = (
            earlier.purpose == body.purpose
            and earlier.declared_type == body.content_type
            and earlier.declared_size == body.size_bytes
            and earlier.filename == clean_filename(body.filename)
        )
        if not same:
            raise ConflictError(
                "IDEMPOTENCY_CONFLICT", "This Idempotency-Key was used for another upload."
            )
        if earlier.status != MediaStatus.PENDING:  # its file arrived: no second form for it
            raise ConflictError(
                "IDEMPOTENCY_CONFLICT", "The upload with this Idempotency-Key is already complete."
            )
        return earlier

    async def _check_quota(
        self, owner_id: uuid.UUID, spec: PurposeSpec, size: int, now: datetime
    ) -> None:
        if spec.owner_quota_bytes is None:
            return
        everything = int((await self.session.execute(select(_taken(now)))).scalar_one())
        if everything + size > self.ctx.budget_bytes * BUDGET_SHARE:
            log.error("media_storage_full", used_bytes=everything)
            raise ConflictError(
                "MEDIA_STORAGE_FULL", "Uploads are not possible at the moment. Try again later."
            )
        used_stmt = select(_taken(now)).where(
            Media.owner_id == owner_id, Media.purpose == spec.name
        )
        used = int((await self.session.execute(used_stmt)).scalar_one())
        if used + size > spec.owner_quota_bytes:
            raise ConflictError(
                "MEDIA_QUOTA_EXCEEDED",
                "You have used all the storage for this kind of upload. Remove some files, and "
                "try again in an hour.",
                {"quota_bytes": spec.owner_quota_bytes, "used_bytes": used},
            )

    def _target(self, item: Media, spec: PurposeSpec, now: datetime) -> UploadTarget:
        if self.ctx.mode == "direct":
            item.raw_key = item.raw_key or f"raw/{item.id}"
            # The announced size is what the quota counted, so the bucket takes no more.
            largest = item.declared_size or spec.max_bytes
            form: PresignedUpload = self.ctx.private.presign_post(
                item.raw_key, item.declared_type, largest, UPLOAD_LINK_TTL
            )
            return UploadTarget(
                mode="direct",
                method="POST",
                url=form.url,
                fields=form.fields,
                expires_at=form.expires_at,
            )
        return UploadTarget(
            mode="proxy",
            method="PUT",
            url=f"{self.ctx.api_prefix}/media/{item.id}/content",
            fields={},
            expires_at=now + UPLOAD_LINK_TTL,
        )

    # --- receive and complete ----------------------------------------------------------

    async def receive(self, media_id: uuid.UUID, owner_id: uuid.UUID, data: bytes) -> Media:
        """Proxy mode: the file came through the API. Saved to quarantine, then completed."""
        item = await self.owned(media_id, owner_id)
        if item.status != MediaStatus.PENDING:
            return item
        spec = self.ctx.purposes.get(item.purpose)
        if spec is None:
            raise unknown_purpose(item.purpose)
        if len(data) > spec.max_bytes:
            raise too_large(spec)
        raw_key = item.raw_key = item.raw_key or f"raw/{item.id}"
        await self.session.commit()  # no connection held while the file is saved
        await self.ctx.private.save(
            raw_key, data, content_type="application/octet-stream", cache_control=None
        )
        return await self.complete(media_id, owner_id)

    async def complete(self, media_id: uuid.UUID, owner_id: uuid.UUID) -> Media:
        item = await self.owned(media_id, owner_id)
        if item.status != MediaStatus.PENDING:
            await self.session.commit()
            return item  # called again: the current state
        spec = self.ctx.purposes.get(item.purpose)
        if spec is None:
            raise unknown_purpose(item.purpose)
        raw_key = item.raw_key or f"raw/{item.id}"
        # While a storage that hangs is asked, no connection to the database is held: a few of
        # these at once would leave none for everybody else.
        await self.session.commit()
        info = await self._arrived(raw_key)
        item = await self.owned(media_id, owner_id, for_update=True)
        if item.status != MediaStatus.PENDING:
            await self.session.commit()
            return item  # called twice at once, and the other was first
        item.raw_key = raw_key
        if info is None:
            raise ConflictError(
                "MEDIA_NOT_UPLOADED", "The file has not arrived. Upload it, then complete."
            )
        if info.size > spec.max_bytes or info.size != item.declared_size:
            # Not what was announced. The link still works until it expires: upload again.
            declared = item.declared_size
            await self.session.commit()
            with suppress(TimeoutError):  # the cleanup job finds what is left
                async with asyncio.timeout(STORAGE_SECONDS):
                    await delete_files(self.ctx.private, [raw_key])
            raise UnprocessableError(
                "MEDIA_SIZE_MISMATCH",
                "The file that arrived is not the size that was announced.",
                {"declared": declared, "received": info.size},
            )
        item.status = MediaStatus.UPLOADED
        item.next_attempt_at = self.ctx.clock()
        item.expires_at = None
        await self.session.commit()
        self.ctx.wake()
        return item

    async def _arrived(self, raw_key: str) -> ObjectInfo | None:
        try:
            async with asyncio.timeout(STORAGE_SECONDS):
                return await self.ctx.private.head(raw_key)
        except Exception as exc:
            if not is_down(exc):
                raise  # such as a wrong key: somebody has to hear of it
            log.warning("media_storage_unavailable", error=type(exc).__name__)
            raise UpstreamUnavailable("storage") from exc

    # --- read and delete ---------------------------------------------------------------

    async def view(self, media_id: uuid.UUID, viewer_id: uuid.UUID) -> MediaView:
        item = await self.session.get(Media, media_id)
        if item is None or item.status == MediaStatus.DELETED:
            raise not_found()
        if item.owner_id != viewer_id and not await self.ctx.access.may_read(
            self.session, viewer_id, as_item(item)
        ):
            raise not_found()
        return build_view(self.ctx, item)

    async def delete(self, media_id: uuid.UUID, owner_id: uuid.UUID) -> None:
        item = await self.session.get(Media, media_id, with_for_update=True)
        if item is None or item.owner_id != owner_id:
            raise not_found()
        if item.status == MediaStatus.DELETED:
            await self.session.commit()
            return
        if item.attached_type is not None:
            raise ConflictError(
                "MEDIA_ALREADY_ATTACHED", "The file is in use. Remove it from where it is used."
            )
        mark_deleted(item, self.ctx.clock())
        await self.session.commit()

    async def owned(
        self, media_id: uuid.UUID, owner_id: uuid.UUID, *, for_update: bool = False
    ) -> Media:
        # Locked, it may have changed since it was last read here.
        item = await self.session.get(
            Media, media_id, with_for_update=for_update, populate_existing=for_update
        )
        if item is None or item.owner_id != owner_id or item.status == MediaStatus.DELETED:
            raise not_found()
        return item


def mark_deleted(item: Media, now: datetime | None) -> None:
    """The cleanup job removes the files, then the row. Without a time it does so first."""
    item.status = MediaStatus.DELETED
    item.attached_type = item.attached_id = item.attached_at = None
    item.expires_at = now


async def ingest(
    session: AsyncSession,
    ctx: MediaContext,
    owner_id: uuid.UUID,
    purpose: str,
    data: bytes,
    filename: str | None,
) -> tuple[Media, list[str]]:
    """An image the server has itself (seed data, an import), processed right away. Uploads
    from users never come this way: they go through quarantine and the worker.

    Raises the image errors of app.core.images. The item is ready and unattached, added to the
    session but not committed. On failure the caller removes the returned keys' files."""
    spec = ctx.purposes.get(purpose)
    if spec is None or spec.kind != "image":
        raise unknown_purpose(purpose)
    made = await make_variants_async(data, spec.variants)
    media_id = uuid7()
    store = ctx.store(spec.visibility)
    variants: dict[str, Any] = {}
    saved: list[str] = []
    try:
        for name, variant in made.sizes.items():
            key = variant_key(media_id, name, variant.data, "webp")
            await store.save(key, variant.data, content_type="image/webp", cache_control=IMMUTABLE)
            saved.append(key)
            variants[name] = {
                "key": key,
                "w": variant.width,
                "h": variant.height,
                "bytes": len(variant.data),
            }
    except BaseException:
        await delete_files(store, saved)
        raise
    biggest = max(made.sizes.values(), key=lambda v: v.width * v.height)
    item = Media(
        id=media_id,
        owner_id=owner_id,
        purpose=spec.name,
        visibility=spec.visibility,
        status=MediaStatus.READY,
        filename=clean_filename(filename) if filename else None,
        declared_type=made.source_type,
        declared_size=len(data),
        content_type="image/webp",
        size_bytes=sum(v["bytes"] for v in variants.values()),
        width=biggest.width,
        height=biggest.height,
        checksum_sha256=hashlib.sha256(data).hexdigest(),
        variants=variants,
        expires_at=ctx.clock() + spec.unattached_ttl,
    )
    session.add(item)
    await session.flush()
    return item, saved


async def reset_stuck(session: AsyncSession, before: datetime, now: datetime) -> int:
    """Items whose worker died mid-way go back in the queue. After the last attempt they fail:
    the file itself may be what stops the server."""
    stuck = (Media.status == MediaStatus.PROCESSING, Media.updated_at < before)
    await session.execute(
        update(Media)
        .where(*stuck, Media.attempts >= MAX_ATTEMPTS)
        .values(
            status=MediaStatus.FAILED,
            error_code="processing_stopped",
            next_attempt_at=None,
            updated_at=func.now(),
        )
    )
    result = await session.execute(
        update(Media)
        .where(*stuck)
        .values(status=MediaStatus.UPLOADED, next_attempt_at=now, updated_at=func.now())
    )
    return int(result.rowcount)  # type: ignore[attr-defined]
