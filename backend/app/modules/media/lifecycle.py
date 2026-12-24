"""The media tick jobs (M§9.3). media_cleanup: files first, then rows.

Phase 1 marks due items `deleted` under their row locks, skipping rows another transaction
holds (an attach in progress). Phase 2 deletes their files with no transaction open. Phase 3
deletes the rows whose files are all gone; the rest stay `deleted` for the next tick.
"""

import asyncio
import time
import uuid
from collections.abc import Callable, Collection
from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import (
    ColumnElement,
    Text,
    and_,
    bindparam,
    delete,
    func,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY

from app.contracts.media import MediaStatus
from app.core.errors import AppError
from app.core.images import make_variants_async, probe
from app.core.storage import (
    IMMUTABLE,
    ObjectMissingError,
    ObjectTooLargeError,
    StoredObject,
    delete_files,
)
from app.core.worker import Sessions
from app.modules.media.context import MediaContext
from app.modules.media.models import Media
from app.modules.media.service import file_keys, mark_deleted, reset_stuck, variant_key

log = structlog.get_logger()

BATCH = 200
DELETES_AT_ONCE = 8
RAW_LISTED = 1000
STUCK_AFTER = timedelta(minutes=10)  # processing this long: the worker died
FAILED_KEPT = timedelta(hours=24)  # so the owner can see why


async def cleanup(
    sessions: Sessions,
    ctx: MediaContext,
    now: datetime,
    limit: int = BATCH,
    seconds: float = 15.0,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, int]:
    """Batch after batch, while there is time and something left."""
    stop = clock() + seconds
    async with sessions() as session, session.begin():
        reset = await reset_stuck(session, now - STUCK_AFTER, now)
    deleted = 0
    failed: set[uuid.UUID] = set()  # their files could not be deleted: the next tick tries again
    while True:
        files = await _take_due(sessions, now, limit, failed)
        gone = await _delete_files_of(ctx, files)
        failed |= files.keys() - gone
        if gone:
            async with sessions() as session, session.begin():
                result = await session.execute(
                    delete(Media).where(Media.id.in_(gone), Media.status == MediaStatus.DELETED)
                )
                deleted += int(result.rowcount)  # type: ignore[attr-defined]
        if len(files) < limit or clock() >= stop:
            break
    swept = await _sweep_raw(sessions, ctx, now, limit)
    swept += await _sweep_unknown_raw(sessions, ctx, now)
    return {"media_deleted": deleted, "media_reset": reset, "media_raw_swept": swept}


Files = dict[uuid.UUID, tuple[str, list[str]]]


async def _take_due(
    sessions: Sessions, now: datetime, limit: int, skip: Collection[uuid.UUID]
) -> Files:
    """Mark the next due items as deleted. What an admin removed goes first. After that the
    owners take turns, so one with a lot to remove does not keep the others waiting."""
    is_due = or_(
        Media.status == MediaStatus.DELETED,
        and_(Media.status == MediaStatus.PENDING, Media.expires_at < now),
        and_(
            Media.status == MediaStatus.READY,
            Media.attached_type.is_(None),
            Media.expires_at < now,
        ),
        and_(Media.status == MediaStatus.FAILED, Media.updated_at < now - FAILED_KEPT),
    )
    turns = (
        select(
            Media.id,
            func.row_number()
            .over(partition_by=Media.owner_id, order_by=(Media.expires_at, Media.id))
            .label("turn"),
        )
        .where(
            is_due,
            Media.id.not_in(skip),
        )
        .subquery()
    )
    by_admin = and_(Media.status == MediaStatus.DELETED, Media.expires_at.is_(None))
    async with sessions() as session, session.begin():
        due = (
            select(Media)
            .join(turns, turns.c.id == Media.id)
            # Again: an item that was attached a moment ago is checked as it is once locked.
            .where(is_due)
            .order_by(by_admin.desc(), turns.c.turn, Media.expires_at.nulls_first(), Media.id)
            .limit(limit)
            .with_for_update(of=Media, skip_locked=True)
        )
        files: Files = {}
        for item in (await session.execute(due)).scalars():
            files[item.id] = (item.visibility, file_keys(item))
            if item.status != MediaStatus.DELETED:
                mark_deleted(item, now)
    return files


async def _delete_files_of(ctx: MediaContext, files: Files) -> set[uuid.UUID]:
    """The items whose files are all gone."""
    some = asyncio.Semaphore(DELETES_AT_ONCE)

    async def one(media_id: uuid.UUID, visibility: str, keys: list[str]) -> bool:
        async with some:
            return await _delete_all(ctx, visibility, keys, media_id)

    done = await asyncio.gather(*(one(i, *found) for i, found in files.items()))
    return {media_id for media_id, ok in zip(files, done, strict=True) if ok}


async def _delete_all(
    ctx: MediaContext, visibility: str, keys: list[str], media_id: uuid.UUID
) -> bool:
    ok = True
    for index, key in enumerate(keys):
        # The raw upload (always first, see file_keys) is in the private store.
        is_raw = key.startswith("raw/")
        store = ctx.private if is_raw else ctx.store(visibility)
        try:
            await store.delete(key)
        except Exception as exc:
            log.warning(
                "media_file_delete_failed", media_id=str(media_id), index=index, exc_info=exc
            )
            ok = False
    return ok


async def _sweep_raw(sessions: Sessions, ctx: MediaContext, now: datetime, limit: int) -> int:
    """Processed or failed items whose raw upload could not be deleted then."""
    async with sessions() as session, session.begin():
        rows = (
            await session.execute(
                select(Media.id, Media.raw_key)
                .where(
                    Media.status.in_((MediaStatus.READY, MediaStatus.FAILED)),
                    Media.raw_key.is_not(None),
                    Media.updated_at < now - STUCK_AFTER,
                )
                .limit(limit)
            )
        ).all()
    swept = 0
    for media_id, raw_key in rows:
        assert raw_key is not None
        try:
            await ctx.private.delete(raw_key)
        except Exception as exc:
            log.warning("media_raw_delete_failed", media_id=str(media_id), exc_info=exc)
            continue
        async with sessions() as session, session.begin():
            await session.execute(
                update(Media)
                .where(Media.id == media_id, Media.raw_key == raw_key)
                .values(raw_key=None, updated_at=func.now())
            )
        swept += 1
    return swept


async def _sweep_unknown_raw(sessions: Sessions, ctx: MediaContext, now: datetime) -> int:
    """Raw files that no waiting upload names: a form can be used again until it expires, also
    after its item was processed or removed. Keys sort by age, so the oldest are seen first."""
    found = await ctx.private.list_objects("raw/", RAW_LISTED)
    old = [o.key for o in found if o.modified < now - STUCK_AFTER]
    if not old:
        return 0
    async with sessions() as session:
        rows = await session.execute(select(Media.raw_key).where(Media.raw_key.in_(old)))
        known = set(rows.scalars())
    unknown = [key for key in old if key not in known]
    await delete_files(ctx.private, unknown)
    return len(unknown)


# --- media_backfill (M§9.3) ------------------------------------------------------------

BACKFILL_BATCH = 20
BACKFILL_MIN_SECONDS = 3.0  # what one more photo may take; below this the job stops early
# Photos that existed before the media service: a large size only, no measurements. Those whose
# large file is broken or gone get error_code "backfill_failed" and are not tried again.
BACKFILL_FAILED = "backfill_failed"


def _legacy() -> ColumnElement[bool]:
    return and_(
        Media.status == MediaStatus.READY,
        Media.width.is_(None),
        Media.error_code.is_(None),
        Media.variants.has_key("large"),
        ~Media.variants.has_key("thumb"),
    )


async def backfill(
    sessions: Sessions,
    ctx: MediaContext,
    limit: int = BACKFILL_BATCH,
    seconds: float = 25.0,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, int]:
    """Make the missing sizes of legacy photos from their large file, and measure them.

    Reads and writes files with no transaction open; then records them only if the item has not
    changed meanwhile, else removes what it made. Returns how many were done and how many are
    left: 0 left means the job is finished for good."""
    deadline = clock() + seconds
    async with sessions() as session:
        rows = (
            await session.execute(
                select(Media.id, Media.purpose, Media.visibility, Media.variants)
                .where(_legacy())
                .order_by(Media.id)
                .limit(limit)
            )
        ).all()
    done = 0
    for media_id, purpose, visibility, variants in rows:
        if deadline - clock() < BACKFILL_MIN_SECONDS:
            break
        if await _backfill_one(sessions, ctx, media_id, purpose, visibility, variants):
            done += 1
    async with sessions() as session:
        left = (await session.execute(select(func.count()).where(_legacy()))).scalar_one()
    return {"media_backfilled": done, "media_backfill_left": int(left)}


async def _backfill_one(
    sessions: Sessions,
    ctx: MediaContext,
    media_id: uuid.UUID,
    purpose: str,
    visibility: str,
    variants: dict[str, Any],
) -> bool:
    spec = ctx.purposes.get(purpose)
    large_key: str = variants["large"]["key"]
    store = ctx.store(visibility)
    missing = [v for v in spec.variants if v.name not in variants] if spec else []
    try:
        if spec is None or spec.kind != "image":
            raise ValueError(f"not an image purpose: {purpose}")
        data = await store.get(large_key, spec.max_bytes)
        width, height = probe(data)
        made = await make_variants_async(data, missing) if missing else None
    except (ObjectMissingError, ObjectTooLargeError, AppError, ValueError) as exc:
        log.warning("media_backfill_failed", media_id=str(media_id), error=type(exc).__name__)
        async with sessions() as session, session.begin():
            await session.execute(
                update(Media)
                .where(Media.id == media_id, Media.variants == variants)
                .values(error_code=BACKFILL_FAILED, updated_at=func.now())
            )
        return False
    # Anything else (the store is unreachable) propagates: the job fails and runs next tick.
    new: dict[str, Any] = {"large": {"key": large_key, "w": width, "h": height, "bytes": len(data)}}
    saved: list[str] = []
    try:
        for name, variant in (made.sizes if made else {}).items():
            key = variant_key(media_id, name, variant.data, "webp")
            await store.save(key, variant.data, content_type="image/webp", cache_control=IMMUTABLE)
            saved.append(key)
            new[name] = {
                "key": key,
                "w": variant.width,
                "h": variant.height,
                "bytes": len(variant.data),
            }
        async with sessions() as session, session.begin():
            found = await session.execute(
                update(Media)
                .where(
                    Media.id == media_id,
                    Media.status == MediaStatus.READY,
                    Media.variants == variants,
                )
                .values(
                    variants=new,
                    width=width,
                    height=height,
                    size_bytes=sum(v["bytes"] for v in new.values()),
                    updated_at=func.now(),
                )
                .returning(Media.id)
            )
            recorded = found.first() is not None
    except BaseException:
        await delete_files(store, saved)
        raise
    if not recorded:  # removed or changed meanwhile: what was just made belongs to nobody
        await delete_files(store, saved)
    return recorded


# --- media_reconcile (M§9.3) -----------------------------------------------------------

RECONCILE_KEYS = 1000
RAW_KEPT = timedelta(days=1)
PUBLIC_PREFIXES = ("m/", "tours/")
PRIVATE_PREFIXES = ("raw/", "d/")


_VARIANT_KEYS = text(
    "SELECT v.value->>'key' FROM media, jsonb_each(media.variants) AS v"
    " WHERE v.value->>'key' = ANY(:keys)"
).bindparams(bindparam("keys", type_=ARRAY(Text)))


def reconcile_due(now: datetime) -> bool:
    """Weekly: the first tick of Monday (UTC). Ticks come every 30 minutes."""
    return now.weekday() == 0 and now.hour == 0 and now.minute < 30


async def reconcile(
    sessions: Sessions, ctx: MediaContext, now: datetime, limit: int = RECONCILE_KEYS
) -> dict[str, int]:
    """List the buckets and log keys that no item knows, and raw uploads older than a day, as
    media_orphan_found. Deletes nothing: it is how we learn whether anything leaks."""
    listed: list[tuple[str, StoredObject]] = []
    for name, store, prefixes in (
        ("public", ctx.public, PUBLIC_PREFIXES),
        ("private", ctx.private, PRIVATE_PREFIXES),
    ):
        for prefix in prefixes:
            if len(listed) >= limit:
                break
            found = await store.list_objects(prefix, limit - len(listed))
            listed += [(name, o) for o in found]
    if not listed:
        return {"media_keys_checked": 0, "media_orphans": 0}
    keys = [o.key for _, o in listed]
    async with sessions() as session:
        raw = await session.execute(select(Media.raw_key).where(Media.raw_key.in_(keys)))
        stored = await session.execute(_VARIANT_KEYS, {"keys": keys})
        known = {k for (k,) in raw} | {k for (k,) in stored}
    orphans = 0
    for store_name, obj in listed:
        old_raw = obj.key.startswith("raw/") and obj.modified < now - RAW_KEPT
        if obj.key in known and not old_raw:
            continue
        orphans += 1
        log.warning(
            "media_orphan_found",
            store=store_name,
            key=obj.key,
            size=obj.size,
            modified=obj.modified.isoformat(),
            reason="old_raw" if obj.key in known else "unknown",
        )
    return {"media_keys_checked": len(listed), "media_orphans": orphans}
