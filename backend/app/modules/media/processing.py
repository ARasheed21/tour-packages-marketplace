"""The MediaProcess worker step (M§9.2): check raw uploads and store what may be served.

Claiming and recording are short transactions; reading, decoding and saving the files hold no
database connection. Decoding stays one image at a time per process (app.core.images).
"""

import hashlib
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import func, select, update

from app.contracts.media import MediaStatus, PurposeSpec
from app.core.errors import AppError
from app.core.images import make_variants_async
from app.core.metrics import Metrics
from app.core.storage import (
    IMMUTABLE,
    ObjectMissingError,
    ObjectTooLargeError,
    attachment,
    delete_files,
)
from app.core.worker import Sessions, Step, StepResult, backoff_delay
from app.modules.media.context import MediaContext
from app.modules.media.models import Media
from app.modules.media.service import variant_key

log = structlog.get_logger()

BATCH_SIZE = 2  # decoding is slow and memory-hungry; the worker comes back for more
MAX_ATTEMPTS = 3

# What the image checks answer, as the item's error_code.
_CONTENT_ERRORS = {
    "UNSUPPORTED_MEDIA_TYPE": "unsupported_content",
    "IMAGE_TOO_LARGE": "too_many_pixels",
}


class ContentError(Exception):
    """The file itself is wrong: trying again will not help."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class _Claimed:
    id: uuid.UUID
    purpose: str
    visibility: str
    raw_key: str
    filename: str | None
    attempts: int


@dataclass(frozen=True)
class _Result:
    variants: dict[str, Any]
    content_type: str
    width: int | None
    height: int | None
    checksum: str

    @property
    def keys(self) -> list[str]:
        return [v["key"] for v in self.variants.values()]


class MediaProcess(Step):
    name = "media"

    def __init__(
        self,
        ctx: MediaContext,
        *,
        metrics: Metrics | None = None,
        batch_size: int = BATCH_SIZE,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.ctx = ctx
        self._metrics = metrics
        self._batch_size = batch_size
        self._clock = clock or ctx.clock

    async def run(self, sessions: Sessions) -> StepResult:
        claimed = await self._claim(sessions)
        for item in claimed:
            started = time.monotonic()
            result = await self._process(sessions, item)
            if self._metrics is not None:
                self._metrics.media(result, time.monotonic() - started)
        async with sessions() as session, session.begin():
            next_due = (
                await session.execute(
                    select(func.min(Media.next_attempt_at)).where(
                        Media.status == MediaStatus.UPLOADED
                    )
                )
            ).scalar_one()
        return StepResult(done=len(claimed), next_due=next_due)

    async def _claim(self, sessions: Sessions) -> list[_Claimed]:
        now = self._clock()
        async with sessions() as session, session.begin():
            due = (
                select(Media.id)
                .where(Media.status == MediaStatus.UPLOADED, Media.next_attempt_at <= now)
                .order_by(Media.next_attempt_at, Media.id)
                .limit(self._batch_size)
                .with_for_update(skip_locked=True)
            )
            ids = list((await session.execute(due)).scalars())
            if not ids:
                return []
            rows = await session.execute(
                update(Media)
                .where(Media.id.in_(ids))
                .values(
                    status=MediaStatus.PROCESSING,
                    attempts=Media.attempts + 1,
                    updated_at=func.now(),
                )
                .returning(
                    Media.id,
                    Media.purpose,
                    Media.visibility,
                    Media.raw_key,
                    Media.filename,
                    Media.attempts,
                )
            )
            claimed = {
                r.id: _Claimed(r.id, r.purpose, r.visibility, r.raw_key, r.filename, r.attempts)
                for r in rows
            }
        return [claimed[i] for i in ids]

    async def _process(self, sessions: Sessions, item: _Claimed) -> str:
        """The outcome, for the metrics: ready, failed, retry or stale."""
        spec = self.ctx.purposes.get(item.purpose)
        try:
            if spec is None:
                raise ContentError("unknown_purpose")
            result = await self._make(item, spec)
        except ContentError as exc:
            await delete_files(self.ctx.private, [item.raw_key])
            await self._fail(sessions, item, exc.code)
            return "failed"
        except Exception as exc:  # the store could not be reached: try again later
            log.warning("media_storage_failed", media_id=str(item.id), exc_info=exc)
            if item.attempts >= MAX_ATTEMPTS:
                await self._fail(sessions, item, "storage_error")
                return "failed"
            await self._retry(sessions, item)
            return "retry"
        assert spec is not None
        if not await self._record(sessions, item, spec, result):
            # Cleanup took the item back meanwhile: what was just saved belongs to nobody.
            await delete_files(self.ctx.store(item.visibility), result.keys)
            return "stale"
        await self.forget_raw(sessions, item.id, item.raw_key)
        return "ready"

    async def _make(self, item: _Claimed, spec: PurposeSpec) -> _Result:
        try:
            data = await self.ctx.private.get(item.raw_key, spec.max_bytes)
        except ObjectMissingError:
            raise ContentError("missing_upload") from None
        except ObjectTooLargeError:
            raise ContentError("too_large") from None
        checksum = hashlib.sha256(data).hexdigest()
        store = self.ctx.store(item.visibility)
        saved: list[str] = []
        try:
            if spec.kind == "document":
                if not data.startswith(b"%PDF-"):
                    raise ContentError("unsupported_content")
                key = variant_key(item.id, "file", data, "pdf")
                await store.save(
                    key,
                    data,
                    content_type="application/pdf",
                    cache_control=IMMUTABLE,
                    content_disposition=attachment(item.filename),
                )
                saved.append(key)
                variants = {"file": {"key": key, "bytes": len(data)}}
                return _Result(variants, "application/pdf", None, None, checksum)
            try:
                made = await make_variants_async(data, spec.variants)
            except AppError as exc:
                raise ContentError(_CONTENT_ERRORS.get(exc.code, "unsupported_content")) from None
            del data  # the original is not needed any more; the variants are
            variants = {}
            for name, variant in made.sizes.items():
                key = variant_key(item.id, name, variant.data, "webp")
                await store.save(
                    key, variant.data, content_type="image/webp", cache_control=IMMUTABLE
                )
                saved.append(key)
                variants[name] = {
                    "key": key,
                    "w": variant.width,
                    "h": variant.height,
                    "bytes": len(variant.data),
                }
            biggest = max(made.sizes.values(), key=lambda v: v.width * v.height)
            return _Result(variants, "image/webp", biggest.width, biggest.height, checksum)
        except BaseException:
            await delete_files(store, saved)
            raise

    async def _record(
        self, sessions: Sessions, item: _Claimed, spec: PurposeSpec, result: _Result
    ) -> bool:
        now = self._clock()
        async with sessions() as session, session.begin():
            # The raw key stays until the raw file is gone (forget_raw), so a crash in between
            # leaves a row that still names it, and cleanup removes it.
            found = await session.execute(
                update(Media)
                .where(
                    Media.id == item.id,
                    Media.status == MediaStatus.PROCESSING,
                    Media.attempts == item.attempts,
                )
                .values(
                    status=MediaStatus.READY,
                    variants=result.variants,
                    content_type=result.content_type,
                    width=result.width,
                    height=result.height,
                    size_bytes=sum(v["bytes"] for v in result.variants.values()),
                    checksum_sha256=result.checksum,
                    error_code=None,
                    next_attempt_at=None,
                    expires_at=now + spec.unattached_ttl,
                    updated_at=func.now(),
                )
                .returning(Media.attached_type)
            )
            row = found.first()
            if row is None:
                return False
            if row.attached_type is not None:  # attached already: it does not expire
                await session.execute(
                    update(Media).where(Media.id == item.id).values(expires_at=None)
                )
        return True

    async def forget_raw(self, sessions: Sessions, media_id: uuid.UUID, raw_key: str) -> None:
        """Delete the raw upload, then the row's note of it. A failed delete is left to cleanup."""
        try:
            await self.ctx.private.delete(raw_key)
        except Exception as exc:
            log.warning("media_raw_delete_failed", media_id=str(media_id), exc_info=exc)
            return
        async with sessions() as session, session.begin():
            await session.execute(
                update(Media)
                .where(Media.id == media_id, Media.raw_key == raw_key)
                .values(raw_key=None)
            )

    async def _fail(self, sessions: Sessions, item: _Claimed, code: str) -> None:
        async with sessions() as session, session.begin():
            await session.execute(
                update(Media)
                .where(Media.id == item.id, Media.status == MediaStatus.PROCESSING)
                .values(
                    status=MediaStatus.FAILED,
                    error_code=code,
                    next_attempt_at=None,
                    updated_at=func.now(),
                )
            )
        log.info("media_failed", media_id=str(item.id), error_code=code)

    async def _retry(self, sessions: Sessions, item: _Claimed) -> None:
        when = self._clock() + backoff_delay(item.attempts)
        async with sessions() as session, session.begin():
            await session.execute(
                update(Media)
                .where(Media.id == item.id, Media.status == MediaStatus.PROCESSING)
                .values(status=MediaStatus.UPLOADED, next_attempt_at=when, updated_at=func.now())
            )
