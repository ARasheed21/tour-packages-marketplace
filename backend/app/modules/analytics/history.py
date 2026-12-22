"""The history of what was on offer (N§8): each run compares now with the open rows and writes
only what changed. Changes between two runs show at the second one."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.analytics import HistoryItem
from app.modules.analytics.context import AnalyticsContext
from app.modules.analytics.models import AnalyticsCursor, AnalyticsHistory
from app.modules.analytics.ports import HistorySource
from app.modules.analytics.rollup import LOCK

LIMIT = 5000  # offers compared per kind and run

H = AnalyticsHistory


async def compare_offers(
    sessions: async_sessionmaker[AsyncSession],
    ctx: AnalyticsContext,
    now: datetime,
    limit: int = LIMIT,
) -> int:
    """Bring the history up to date. Returns how many offers appeared, changed or went."""
    if not ctx.enabled:
        return 0
    changed = 0
    for source in ctx.history:
        async with sessions() as session, session.begin():
            changed += await _compare(session, source, now, limit)
    return changed


async def _compare(session: AsyncSession, source: HistorySource, now: datetime, limit: int) -> int:
    # Days are positive, so 0 is free for this. Two runs at once would both see a change.
    await session.execute(select(func.pg_advisory_xact_lock(LOCK, 0)))
    cursor = AnalyticsCursor.kind == source.kind
    after = await session.scalar(select(AnalyticsCursor.after).where(cursor))
    items = await source.current(session, after=after, limit=limit)

    # Only the part of the list that was read is compared: an offer past its end is not gone.
    stmt = select(H.id, H.item_id, H.subject_id, H.owner_id, H.values).where(
        H.kind == source.kind, H.valid_to.is_(None)
    )
    if after is not None:
        stmt = stmt.where(H.item_id > after)
    cut_short = len(items) >= limit
    if cut_short:
        stmt = stmt.where(H.item_id <= items[-1].item_id)
    known = {row.item_id: row for row in await session.execute(stmt)}

    new: list[HistoryItem] = []
    for item in items:
        row = known.get(item.item_id)
        same = row is not None and (row.subject_id, row.owner_id, row.values) == (
            item.subject_id,
            item.owner_id,
            item.values.model_dump(mode="json"),
        )
        if same:
            del known[item.item_id]
        else:
            new.append(item)
    if known:  # changed or gone
        ids = [row.id for row in known.values()]
        await session.execute(
            update(H)
            .where(H.id.in_(ids))
            .values(valid_to=now)
            .execution_options(synchronize_session=False)
        )
    if new:
        await session.execute(
            insert(H),
            [
                {
                    "id": uuid4(),
                    "kind": source.kind,
                    "item_id": item.item_id,
                    "subject_id": item.subject_id,
                    "owner_id": item.owner_id,
                    "values": item.values.model_dump(mode="json"),
                    "valid_from": now,
                }
                for item in new
            ],
        )
    if cut_short:
        last = items[-1].item_id
        await session.execute(
            pg_insert(AnalyticsCursor)
            .values(kind=source.kind, after=last)
            .on_conflict_do_update(index_elements=["kind"], set_={"after": last})
        )
    elif after is not None:
        await session.execute(delete(AnalyticsCursor).where(cursor))
    return len(new) + len(known.keys() - {item.item_id for item in new})
