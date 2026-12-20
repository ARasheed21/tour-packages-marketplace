"""The only part of the media service other modules may import (G7).

None of these functions commits: the caller commits, so that attaching a file and saving the
feature's own row happen in one transaction."""

import uuid
from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.media import MediaStatus, MediaView
from app.core.errors import ConflictError, UnprocessableError
from app.modules.media.context import MediaContext, MediaDep, get_media
from app.modules.media.lifecycle import backfill as backfill_media
from app.modules.media.lifecycle import cleanup as cleanup_media
from app.modules.media.lifecycle import reconcile as reconcile_media
from app.modules.media.lifecycle import reconcile_due
from app.modules.media.models import Media
from app.modules.media.service import build_view, ingest, mark_deleted, not_found

__all__ = [
    "MediaContext",
    "MediaDep",
    "MediaView",
    "attach",
    "backfill_media",
    "cleanup_media",
    "detach",
    "get_media",
    "ingest",
    "reconcile_due",
    "reconcile_media",
    "views",
]


async def attach(
    session: AsyncSession,
    ctx: MediaContext,
    media_id: uuid.UUID,
    *,
    owner_id: uuid.UUID,
    purpose: str,
    target: tuple[str, uuid.UUID],
) -> MediaView:
    """Make a ready item part of `target`, such as ("tour", tour_id). Holds the item's row lock
    until the caller's commit, so the cleanup job cannot remove it meanwhile."""
    item = await session.get(Media, media_id, with_for_update=True, populate_existing=True)
    if item is None or item.owner_id != owner_id or item.status == MediaStatus.DELETED:
        raise not_found()
    if item.purpose != purpose:
        raise UnprocessableError(
            "MEDIA_WRONG_PURPOSE", f"This file was uploaded as {item.purpose}, not {purpose}."
        )
    kind, target_id = target
    if item.attached_type is not None:
        if (item.attached_type, item.attached_id) == (kind, target_id):
            return build_view(ctx, item)  # attached twice: the same result
        raise ConflictError("MEDIA_ALREADY_ATTACHED", "The file is already in use elsewhere.")
    if item.status != MediaStatus.READY:
        raise ConflictError(
            "MEDIA_NOT_READY",
            "The file is not processed yet. Wait until its status is ready.",
            {"status": item.status},
        )
    item.attached_type, item.attached_id = kind, target_id
    item.attached_at = ctx.clock()
    item.expires_at = None
    await session.flush()
    return build_view(ctx, item)


async def detach(
    session: AsyncSession, ctx: MediaContext, media_ids: Collection[uuid.UUID]
) -> None:
    """The items are no longer used: the cleanup job removes their files and rows. The caller
    must remove its own reference to them in the same transaction."""
    if not media_ids:
        return
    stmt = select(Media).where(Media.id.in_(media_ids)).with_for_update()
    for item in (await session.execute(stmt)).scalars():
        mark_deleted(item, ctx.clock())
    await session.flush()


async def views(
    session: AsyncSession, ctx: MediaContext, media_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, MediaView]:
    """Many items in one query, for lists such as tour cards. Missing ids are left out."""
    if not media_ids:
        return {}
    rows = await session.execute(select(Media).where(Media.id.in_(set(media_ids))))
    return {item.id: build_view(ctx, item) for item in rows.scalars()}
