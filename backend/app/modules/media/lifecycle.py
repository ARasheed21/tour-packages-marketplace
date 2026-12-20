"""The media_cleanup tick job (M§9.3): files first, then rows.

Phase 1 marks due items `deleted` under their row locks, skipping rows another transaction
holds (an attach in progress). Phase 2 deletes their files with no transaction open. Phase 3
deletes the rows whose files are all gone; the rest stay `deleted` for the next tick.
"""

import uuid
from datetime import datetime, timedelta

import structlog
from sqlalchemy import and_, delete, func, or_, select, update

from app.contracts.media import MediaStatus
from app.core.worker import Sessions
from app.modules.media.context import MediaContext
from app.modules.media.models import Media
from app.modules.media.service import file_keys, reset_stuck

log = structlog.get_logger()

BATCH = 200
STUCK_AFTER = timedelta(minutes=10)  # processing this long: the worker died
FAILED_KEPT = timedelta(hours=24)  # so the owner can see why


async def cleanup(
    sessions: Sessions, ctx: MediaContext, now: datetime, limit: int = BATCH
) -> dict[str, int]:
    async with sessions() as session, session.begin():
        reset = await reset_stuck(session, now - STUCK_AFTER, now)
        due = (
            select(Media)
            .where(
                or_(
                    Media.status == MediaStatus.DELETED,
                    and_(Media.status == MediaStatus.PENDING, Media.expires_at < now),
                    and_(
                        Media.status == MediaStatus.READY,
                        Media.attached_type.is_(None),
                        Media.expires_at < now,
                    ),
                    and_(Media.status == MediaStatus.FAILED, Media.updated_at < now - FAILED_KEPT),
                )
            )
            .order_by(Media.expires_at.nulls_first(), Media.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        items = list((await session.execute(due)).scalars())
        files: dict[uuid.UUID, tuple[str, list[str]]] = {}
        for item in items:
            files[item.id] = (item.visibility, file_keys(item))
            item.status = MediaStatus.DELETED
            item.attached_type = item.attached_id = item.attached_at = None
        await session.flush()

    gone: list[uuid.UUID] = []
    for media_id, (visibility, keys) in files.items():
        if await _delete_all(ctx, visibility, keys, media_id):
            gone.append(media_id)

    deleted = 0
    if gone:
        async with sessions() as session, session.begin():
            result = await session.execute(
                delete(Media).where(Media.id.in_(gone), Media.status == MediaStatus.DELETED)
            )
            deleted = int(result.rowcount)  # type: ignore[attr-defined]
    swept = await _sweep_raw(sessions, ctx, now, limit)
    return {"media_deleted": deleted, "media_reset": reset, "media_raw_swept": swept}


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
    """Ready items whose raw upload could not be deleted after processing."""
    async with sessions() as session, session.begin():
        rows = (
            await session.execute(
                select(Media.id, Media.raw_key)
                .where(
                    Media.status == MediaStatus.READY,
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
