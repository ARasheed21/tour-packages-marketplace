"""What other code of the project may read: totals and offers, never a single event or a visit
(N§12). For the later pricing engine. docs/analytics/README.md says what the numbers mean."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.models import AnalyticsEvent, AnalyticsHistory, AnalyticsRollup

R = AnalyticsRollup
H = AnalyticsHistory


@dataclass(frozen=True)
class RollupRow:
    """One daily total: `event` happened `events` times in `visits` visits (0 for the server's
    events), in the group that `dims` describes. Buckets are labels such as "4-7" or "91+"; the
    config's `buckets` have their edges. A dimension the event doesn't have is None."""

    day: date
    event: str
    owner_id: UUID | None
    subject_id: UUID | None
    dims: dict[str, str | None]
    events: int
    visits: int
    value: Decimal | None


@dataclass(frozen=True)
class HistoryRow:
    """How an item was on offer from `valid_from` until `valid_to`, or still is (None). Both are
    the moments a scheduled run saw it, so a few hours late. Amounts in `values` are text."""

    item_id: UUID
    subject_id: UUID
    owner_id: UUID
    values: dict[str, Any]
    valid_from: datetime
    valid_to: datetime | None


async def read_rollup(
    session: AsyncSession, name: str, subject_ids: Collection[UUID] | None, start: date, end: date
) -> list[RollupRow]:
    """The daily totals `name` from `start` to `end`, both included, oldest first. None: of
    every subject, and the way to read totals that have no subject. The last 48 hours can still
    change, and are as fresh as the last scheduled run or report."""
    stmt = select(
        R.day, R.event, R.owner_id, R.subject_id, R.dims, R.events, R.visits, R.value
    ).where(R.rollup == name, R.day.between(start, end))
    if subject_ids is not None:
        stmt = stmt.where(R.subject_id.in_(subject_ids))
    rows = await session.execute(stmt.order_by(R.day, R.event, R.key))
    return [RollupRow(*row) for row in rows]


async def read_history(
    session: AsyncSession, kind: str, subject_ids: Collection[UUID] | None, start: datetime
) -> list[HistoryRow]:
    """How everything was on offer since `start`, by item and then time. What began before and
    was still on offer at `start` is in it, with its real `valid_from`."""
    stmt = select(H.item_id, H.subject_id, H.owner_id, H.values, H.valid_from, H.valid_to).where(
        H.kind == kind, or_(H.valid_to.is_(None), H.valid_to > start)
    )
    if subject_ids is not None:
        stmt = stmt.where(H.subject_id.in_(subject_ids))
    rows = await session.execute(stmt.order_by(H.item_id, H.valid_from))
    return [HistoryRow(*row) for row in rows]


async def forget_owner(session: AsyncSession, owner_id: UUID) -> int:
    """Delete everything about an owner who left. Call it once nothing of theirs is on offer, or
    the next run writes it again. Totals of the whole site stay, except that the last 48 hours
    are computed again without it: they name nobody. Returns how many rows. The caller commits."""
    gone = 0
    for model in (AnalyticsEvent, AnalyticsRollup, AnalyticsHistory):
        stmt = delete(model).where(model.owner_id == owner_id)
        result = await session.execute(
            stmt.returning(model.owner_id).execution_options(synchronize_session=False)
        )
        gone += len(result.all())
    return gone
