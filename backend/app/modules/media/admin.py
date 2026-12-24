"""What admins do with uploads (M§8): see usage, find items, remove one with a reason."""

import uuid
from dataclasses import dataclass

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.contracts.media import MediaStatus
from app.core.db import count_rows
from app.core.errors import ConflictError
from app.modules.media.context import MediaContext
from app.modules.media.models import Media
from app.modules.media.schemas import MediaUsage, PurposeUsage, RemovalReason
from app.modules.media.service import mark_deleted, not_found

# What still takes space, or soon will. Deleted items are on their way out.
_LIVE = (
    MediaStatus.PENDING,
    MediaStatus.UPLOADED,
    MediaStatus.PROCESSING,
    MediaStatus.READY,
    MediaStatus.FAILED,
)


@dataclass(frozen=True)
class MediaFilters:
    status: MediaStatus | None = None
    purpose: str | None = None
    owner_id: uuid.UUID | None = None
    attached: bool | None = None


def _filtered(filters: MediaFilters) -> Select[Media]:
    stmt = select(Media)
    if filters.status is not None:
        stmt = stmt.where(Media.status == filters.status)
    else:
        stmt = stmt.where(Media.status != MediaStatus.DELETED)
    if filters.purpose is not None:
        stmt = stmt.where(Media.purpose == filters.purpose)
    if filters.owner_id is not None:
        stmt = stmt.where(Media.owner_id == filters.owner_id)
    if filters.attached is not None:
        attached = Media.attached_type.is_not(None)
        stmt = stmt.where(attached if filters.attached else ~attached)
    return stmt


class MediaAdminService:
    def __init__(self, session: AsyncSession, ctx: MediaContext) -> None:
        self.session = session
        self.ctx = ctx

    async def list_page(
        self, filters: MediaFilters, limit: int, before_id: uuid.UUID | None
    ) -> tuple[list[Media], int]:
        """Newest first: `limit + 1` rows, so the caller can tell whether there are more."""
        stmt = _filtered(filters)
        total = await count_rows(self.session, stmt)
        if before_id is not None:
            stmt = stmt.where(Media.id < before_id)
        rows = await self.session.execute(stmt.order_by(Media.id.desc()).limit(limit + 1))
        return list(rows.scalars()), total

    async def usage(self) -> MediaUsage:
        stored = func.coalesce(Media.size_bytes, Media.declared_size, 0)
        failed = func.count().filter(Media.status == MediaStatus.FAILED)
        legacy = func.count().filter(
            Media.status == MediaStatus.READY,
            Media.width.is_(None),
            ~Media.variants.has_key("thumb"),
        )
        rows = await self.session.execute(
            select(Media.purpose, func.count(), func.sum(stored), failed, legacy)
            .where(Media.status.in_(_LIVE))
            .group_by(Media.purpose)
            .order_by(Media.purpose)
        )
        purposes = [
            PurposeUsage(
                purpose=purpose,
                count=count,
                bytes=int(total or 0),
                failed=failed_count,
                without_sizes=legacy_count,
            )
            for purpose, count, total, failed_count, legacy_count in rows
        ]
        used = sum(p.bytes for p in purposes)
        return MediaUsage(
            used_bytes=used,
            budget_bytes=self.ctx.budget_bytes,
            used_percent=round(100 * used / self.ctx.budget_bytes, 2),
            purposes=purposes,
        )

    async def remove(self, media_id: uuid.UUID, admin_id: uuid.UUID, reason: RemovalReason) -> None:
        """Any item. If a feature uses it, the feature drops it first (its lock, then the
        item's), then the item goes to the cleanup job. Recorded as media.removed."""
        seen = await self.session.get(Media, media_id)
        if seen is None or seen.status == MediaStatus.DELETED:
            raise not_found()
        target = (seen.attached_type, seen.attached_id)
        if seen.attached_type is not None and seen.attached_id is not None:
            hook = self.ctx.removed_hooks.get(seen.attached_type)
            if hook is None:
                raise ConflictError(
                    "MEDIA_ALREADY_ATTACHED",
                    "This file is in use somewhere that cannot let it go from here.",
                )
            await hook(self.session, seen.attached_id, media_id)
        item = await self.session.get(Media, media_id, with_for_update=True, populate_existing=True)
        if item is None or item.status == MediaStatus.DELETED:
            raise not_found()
        if (item.attached_type, item.attached_id) not in (target, (None, None)):
            # Moved somewhere else between the look and the lock: try again.
            raise ConflictError("MEDIA_ALREADY_ATTACHED", "The file changed. Try again.")
        metadata: dict[str, str | int | None] = {
            "purpose": item.purpose,
            "owner_id": str(item.owner_id),
            "status": item.status,
            "size_bytes": item.size_bytes,
        }
        if target[0] is not None:
            metadata |= {"attached_type": target[0], "attached_id": str(target[1])}
        mark_deleted(item, None)  # before everything else that waits for the cleanup
        if self.ctx.audit is not None:
            await self.ctx.audit(
                self.session,
                AuditEntry(
                    action="media.removed",
                    entity_type="media",
                    entity_id=item.id,
                    actor_id=admin_id,
                    reason=reason,
                    metadata=metadata,
                ),
            )
        await self.session.commit()
