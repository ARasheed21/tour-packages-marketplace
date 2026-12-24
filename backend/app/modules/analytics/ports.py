"""What the analytics service needs from its host, which implements it
(app/integrations/analytics.py)."""

from collections.abc import Awaitable, Callable, Collection, Sequence
from typing import Protocol
from uuid import UUID

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.analytics import HistoryItem, ServerEvent, Subject, SubjectRef, VisitContext
from app.contracts.events import Envelope


class SubjectResolver(Protocol):
    async def resolve(
        self, session: AsyncSession, refs: Sequence[SubjectRef], *, public_only: bool
    ) -> dict[SubjectRef, Subject]:
        """The subjects that exist, with their facts now. Left out: unknown ones, an item that
        is not the subject's own, and with `public_only` what visitors can't see."""
        ...

    async def labels(self, session: AsyncSession, ids: Collection[UUID]) -> dict[UUID, str]:
        """What to call these subjects in a report. Left out: those that are gone."""
        ...

    async def known(self, session: AsyncSession, prop: str, values: Collection[str]) -> set[str]:
        """Which of these values of a property (EventSpec.known) really exist."""
        ...


class HistorySource(Protocol):
    kind: str

    async def current(
        self, session: AsyncSession, *, after: UUID | None, limit: int
    ) -> Sequence[HistoryItem]:
        """What is on offer now: the first `limit` items by `item_id`, from the one after
        `after`. None may be left out in between: a missing item counts as gone."""
        ...


class AnalyticsMetrics(Protocol):
    def analytics(self, source: str, outcome: str, count: int = 1) -> None: ...


# Where a call came from.
RequestContext = Callable[[Request], VisitContext]
# The business event behind one of the host's own events; None when it is not counted.
EventMapper = Callable[[AsyncSession, Envelope], Awaitable[ServerEvent | None]]
# Whose numbers a request may see: one owner's, or everybody's with None. A dependency of the
# host that also refuses who may see none. It never reads the owner from the request.
ReportScope = Callable[..., Awaitable[UUID | None]]
