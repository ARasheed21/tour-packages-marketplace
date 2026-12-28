"""The marketplace side of the search core (app/search): its items are the published tours."""

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import ARRAY, Select, String, Text, cast, desc, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import Envelope, TourApprovedData, parse_data
from app.core.clock import utc_now
from app.core.config import Settings
from app.core.metrics import Metrics
from app.core.worker import Sessions, StepResult, backoff_delay
from app.gateway.outbound import ResilientClient, UpstreamUnavailable
from app.models_registry import SEARCH_TABLES
from app.modules.catalog.models import CatalogStatus, Category, Destination
from app.modules.tours.browse import filtered, visible
from app.modules.tours.features import confirmed_count, not_refused
from app.modules.tours.models import Tour
from app.modules.tours.schemas import CENTS, TourFilters
from app.search.answers import Answers
from app.search.budget import Budget
from app.search.cloudflare import WorkersAIEmbedder, WorkersAIReader
from app.search.indexing import EmbedStep, Index
from app.search.names import Names
from app.search.ports import Resolve
from app.search.prompt import instructions
from app.search.service import AI, Search, SearchConfig
from app.search.tables import SearchTables
from app.search.types import Document, Model
from app.search_config import (
    DAY_LIMIT_NEURONS,
    DIMENSIONS,
    EMBEDDERS,
    EXAMPLES,
    FILTERS,
    IGNORED_WORDS,
    MIN_CLOSENESS,
    READER,
    SEARCH_LIMIT_NEURONS,
)

log = structlog.get_logger()

TEXT_VERSION = "1"  # raise it when `documents` or app/search/texts.py builds other texts
_LIST_NAMES = {"min_days": "min_duration", "max_days": "max_duration"}  # else the same name
_BETWEEN = "\x1f"
_INDEX_SECONDS = 8.0  # The worker also sends the emails: it must not wait here for long
# A visitor waits, for both models at once. In their comparison 95 of 100 calls took at most
# 1.56 and 1.07 seconds, but from the live API some take longer (docs/search/README.md).
_VISITOR_SECONDS = 3.0
# The embedder mostly answers within a second. A few of its calls get stuck, and for those a second
# one is faster than waiting. It costs next to nothing; the reader's would cost 9 neurons.
_AGAIN_SECONDS = 1.0
_PAUSE_AFTER_ERROR = timedelta(minutes=5)


def list_filters(filters: Mapping[str, Any]) -> dict[str, Any]:
    """A sentence's filters (app/search_config.py) by their names in the tour list. A sentence can
    hold more decimal places than a price has."""
    values = {_LIST_NAMES.get(name, name): value for name, value in filters.items()}
    for name in ("min_price", "max_price", "min_rating"):
        if name in values:
            values[name] = Decimal(str(values[name])).quantize(CENTS)
    return values


def sentence_filters(filters: Mapping[str, Any]) -> dict[str, Any]:
    """The other way round."""
    names = {ours: name for name, ours in _LIST_NAMES.items()}
    return {names.get(name, name): value for name, value in filters.items()}


SEARCH_CONFIG = SearchConfig(
    FILTERS,
    EMBEDDERS[0],
    MIN_CLOSENESS,
    IGNORED_WORDS,
    embed_again_after=_AGAIN_SECONDS,
    embed_within=_VISITOR_SECONDS,
)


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

    def allowed(self, filters: Mapping[str, Any]) -> Select[str, int]:
        """By the rules of the tour list, with one difference: a feature that the provider hasn't
        answered doesn't hide the tour. It comes after those that have it."""
        wished = filters.get("features") or ()
        preferred = confirmed_count(wished) if wished else literal(0)
        stmt = select(
            cast(Tour.id, String).label("doc_id"), preferred.label("preferred")
        ).select_from(Tour)
        stmt = filtered(visible(stmt), TourFilters(**list_filters(filters)))
        if wished:
            stmt = stmt.where(not_refused(wished)).order_by(desc("preferred"))
        return stmt.order_by(Tour.published_at.desc(), Tour.id.desc())

    async def resolver(self, session: AsyncSession) -> Resolve:
        names = {
            kind: Names(
                (row.name, row.slug)
                for row in await session.execute(
                    select(model.name, model.slug).where(model.status == CatalogStatus.active)
                )
            )
            for kind, model in (("destination", Destination), ("category", Category))
        }

        async def resolve(kind: str, text: str) -> str | None:
            return names[kind].find(text) if kind in names else None

        return resolve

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
    search: Search
    tables: SearchTables
    index: Index
    answers: Answers
    step: SearchStep | None  # None: the AI is off, and only words are indexed
    wake: Callable[[], None]  # the background worker


def search_context(
    settings: Settings, metrics: Metrics | None, sessions: Sessions, wake: Callable[[], None]
) -> SearchContext:
    source = TourSource()
    index = Index(source, SEARCH_TABLES, EMBEDDERS)
    budget = Budget(sessions, SEARCH_TABLES, SEARCH_LIMIT_NEURONS, DAY_LIMIT_NEURONS, utc_now)
    models: _Models | None = None
    if settings.search_ai == "on":
        assert settings.cloudflare_account_id and settings.cloudflare_ai_token  # checked at start
        models = _Models(
            settings.cloudflare_account_id,
            settings.cloudflare_ai_token.get_secret_value(),
            metrics,
        )
    answers = Answers(sessions, SEARCH_TABLES, (READER, EMBEDDERS[0]), _instructions_version())
    search = Search(
        sessions,
        source,
        SEARCH_TABLES,
        SEARCH_CONFIG,
        answers,
        budget,
        models.for_visitors() if models else None,
        utc_now,
    )
    if models is None:
        return SearchContext(search, SEARCH_TABLES, index, answers, None, wake)
    step = EmbedStep(index, models.for_the_index(), budget, delay=backoff_delay, clock=utc_now)
    return SearchContext(search, SEARCH_TABLES, index, answers, SearchStep(step), wake)


def _instructions_version() -> str:
    """Another one when a filter, a feature or an example changes: the reading model's saved
    answers were given without it."""
    told = instructions(FILTERS, date(2000, 1, 1), EXAMPLES)
    return hashlib.sha256(told.encode()).hexdigest()[:16]


class _Models:
    """The models on Workers AI. Each use has a client of its own, so that one that is slow does
    not close the circuit for the others."""

    def __init__(self, account: str, token: str, metrics: Metrics | None) -> None:
        self._account = account
        self._token = token
        self._metrics = metrics

    def _client(self, use: str, seconds: float, at_once: int) -> ResilientClient:
        # The client's own limit is a little shorter than the core's: then a call that takes too
        # long is a failure to it, and after some of those it stops asking for a while.
        return ResilientClient(
            f"workers-ai.{use}",
            timeout=seconds,
            total=seconds - 0.1,
            max_concurrency=at_once,
            metrics=self._metrics,
        )

    def for_visitors(self) -> AI:
        reader = WorkersAIReader(
            self._client("read", _VISITOR_SECONDS, 8),
            self._account,
            self._token,
            READER,
            examples=EXAMPLES,
            seconds=_VISITOR_SECONDS,
            not_sent=(UpstreamUnavailable,),
        )
        return AI(reader, self._embedder(EMBEDDERS[0], "question", _VISITOR_SECONDS, 8))

    def for_the_index(self) -> list[WorkersAIEmbedder]:
        return [self._embedder(model, "index", _INDEX_SECONDS, 4) for model in EMBEDDERS]

    def _embedder(self, model: Model, use: str, seconds: float, at_once: int) -> WorkersAIEmbedder:
        return WorkersAIEmbedder(
            self._client(use, seconds, at_once),
            self._account,
            self._token,
            model,
            DIMENSIONS,
            seconds=seconds,
            not_sent=(UpstreamUnavailable,),
        )
