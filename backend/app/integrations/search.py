"""The marketplace side of the search core (app/search): its items are the published tours."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

import structlog
from sqlalchemy import ARRAY, Select, String, Text, cast, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import Envelope, TourApprovedData, parse_data
from app.core.clock import utc_now
from app.core.config import Settings
from app.core.metrics import Metrics
from app.core.worker import Sessions, StepResult, backoff_delay
from app.gateway.outbound import ResilientClient
from app.models_registry import SEARCH_TABLES
from app.modules.catalog.models import Category, Destination
from app.modules.tours.browse import visible
from app.modules.tours.models import Tour
from app.search.budget import Budget
from app.search.cloudflare import WorkersAIEmbedder
from app.search.indexing import EmbedStep, Index
from app.search.tables import SearchTables
from app.search.types import Document
from app.search_config import DAY_LIMIT_NEURONS, DIMENSIONS, EMBEDDERS, SEARCH_LIMIT_NEURONS

log = structlog.get_logger()

TEXT_VERSION = "1"  # raise it when `documents` or app/search/texts.py builds other texts
_BETWEEN = "\x1f"
_AI_TIMEOUT = 8.0  # seconds. The worker also sends the emails: it must not wait here for long
_PAUSE_AFTER_ERROR = timedelta(minutes=5)


class TourSource:
    """Never the price, the dates, or what is not included: a search for "lunch" must not find
    the tour that says "Not included: lunch"."""

    collection = "tours"
    language = "english"

    def current(self) -> Select[tuple[str, str]]:
        texts = (
            literal(TEXT_VERSION),
            Tour.title,
            Tour.short_description,
            Tour.description,
            Destination.name,
            Category.name,
        )
        included = func.array_to_string(cast(Tour.included_items, ARRAY(Text)), _BETWEEN)
        whole = func.concat_ws(_BETWEEN, *(func.coalesce(t, "") for t in texts), included)
        stmt = select(
            cast(Tour.id, String).label("doc_id"), func.md5(whole).label("fingerprint")
        ).select_from(Tour)
        return visible(self._with_names(stmt))

    async def documents(self, session: AsyncSession, ids: Sequence[str]) -> list[Document]:
        stmt = select(
            Tour.id,
            Tour.title,
            Tour.short_description,
            Tour.description,
            Tour.included_items,
            Destination.name.label("destination"),
            Category.name.label("category"),
        ).where(Tour.id.in_([UUID(i) for i in ids]))
        return [
            Document(
                doc_id=str(row.id),
                title=row.title,
                keywords=", ".join(name for name in (row.destination, row.category) if name),
                text="\n".join(
                    line
                    for line in (
                        row.short_description,
                        row.description,
                        "Included: " + ", ".join(row.included_items) if row.included_items else "",
                    )
                    if line
                ),
            )
            for row in await session.execute(self._with_names(stmt))
        ]

    @staticmethod
    def _with_names[S: Select[*tuple[object, ...]]](stmt: S) -> S:
        return stmt.outerjoin(Destination, Destination.id == Tour.destination_id).outerjoin(
            Category, Category.id == Tour.category_id
        )


class TourApprovedIndexer:
    """A new tour is found by its words at once. It never fails the event: all subscribers share
    one savepoint in the relay, so an error here would also undo and delay the approval's email.
    The comparison every 30 minutes puts right what was missed."""

    def __init__(self, index: Index) -> None:
        self._index = index

    async def __call__(self, session: AsyncSession, envelope: Envelope) -> None:
        try:
            data = parse_data(envelope)
            assert isinstance(data, TourApprovedData)
            async with session.begin_nested():
                await self._index.mark(session, [str(data.tour_id)])
        except Exception as exc:
            # The class only: a message can hold the tour's text.
            log.warning("search_marking_failed", error_type=type(exc).__name__)


class SearchStep:
    """The core's step in our worker, which it never stops: emails and refunds are in it too."""

    name = "search"

    def __init__(self, step: EmbedStep) -> None:
        self._step = step

    async def run(self, sessions: Sessions) -> StepResult:
        try:
            progress = await self._step.run(sessions)
        except Exception as exc:
            log.error("search_step_failed", error_type=type(exc).__name__)
            return StepResult(0, utc_now() + _PAUSE_AFTER_ERROR)
        return StepResult(progress.done, progress.next_due)


@dataclass(frozen=True)
class SearchContext:
    tables: SearchTables
    index: Index
    step: SearchStep | None  # None: the AI is off, and only words are indexed
    wake: Callable[[], None]  # the background worker


def search_context(
    settings: Settings, metrics: Metrics | None, sessions: Sessions, wake: Callable[[], None]
) -> SearchContext:
    index = Index(TourSource(), SEARCH_TABLES, EMBEDDERS)
    if settings.search_ai == "off":
        return SearchContext(SEARCH_TABLES, index, None, wake)
    assert settings.cloudflare_account_id and settings.cloudflare_ai_token  # checked at the start
    token = settings.cloudflare_ai_token.get_secret_value()
    http = ResilientClient("workers-ai.index", timeout=_AI_TIMEOUT, metrics=metrics)
    step = EmbedStep(
        index,
        [
            WorkersAIEmbedder(
                http,
                settings.cloudflare_account_id,
                token,
                model,
                DIMENSIONS,
                seconds=_AI_TIMEOUT,
            )
            for model in EMBEDDERS
        ],
        Budget(sessions, SEARCH_TABLES, SEARCH_LIMIT_NEURONS, DAY_LIMIT_NEURONS, utc_now),
        delay=backoff_delay,
        clock=utc_now,
    )
    return SearchContext(SEARCH_TABLES, index, SearchStep(step), wake)
