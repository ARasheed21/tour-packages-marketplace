"""One search, from a sentence to the ids of what to show, with or without an AI that answers."""

import asyncio
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.search.again import first_answer
from app.search.answers import Answers, Saved
from app.search.budget import Budget, estimated_neurons
from app.search.lists import LIMIT, allowed_only, by_meaning, by_words
from app.search.ports import (
    AIBudgetSpent,
    AINotAsked,
    AIUnavailable,
    Embedder,
    SentenceReader,
    Source,
)
from app.search.ranking import merged
from app.search.reading import checked, read_by_rules, to_look_for
from app.search.tables import SearchTables
from app.search.types import Filter, Hit, Model, Reading

log = structlog.get_logger()

Mode = Literal["full", "no_reading", "words_only"]
Allowed = Callable[[], Awaitable[bool]]

_SHORT = 2  # words. Rules read so few as well as a model does
_NO_SPACES = re.compile("[\u0e00-\u0eff\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff]")  # Thai to Chinese
_CLOSEST = 6


@dataclass(frozen=True)
class SearchConfig:
    filters: Sequence[Filter]
    embedder: Model  # whose numbers in the index are compared
    min_closeness: float  # from this on an item's text has to do with the question
    ignored_words: Sequence[str] = ()  # said in every search, such as "tour"
    # Seconds after which a question is embedded a second time, for the calls that get stuck.
    embed_again_after: float | None = None
    embed_within: float = 3.0  # seconds, for both calls together


@dataclass(frozen=True)
class Found:
    ids: list[str]  # best first
    reading: Reading
    # full: with all the help it needed. no_reading: rules read the sentence.
    # words_only: without search by meaning.
    mode: Mode
    closest_only: bool = False  # nothing matched well, and these are the nearest


@dataclass(frozen=True)
class AI:
    reader: SentenceReader
    embedder: Embedder


@dataclass(frozen=True)
class _Needs:
    reading: bool
    vector: bool


def _with_chosen(
    filters: Sequence[Filter], read: Mapping[str, Any], given: Mapping[str, Any]
) -> dict[str, Any]:
    """What was chosen wins over what a sentence says. Of a range that would end before it starts,
    the sentence's end goes. Wishes are added up: a lost one would hide a provider's "no" to it."""
    together = {**read, **given}
    for item in filters:
        name = item.name
        if item.kind == "any_of" and name in read and name in given:
            either = {*read[name], *given[name]}
            together[name] = [choice.key for choice in item.choices if choice.key in either]
        if name in read and name not in given and item.other_end and item.other_end in given:
            chosen = given[item.other_end]
            if read[name] < chosen if item.kind == "at_most" else read[name] > chosen:
                del together[name]
    return together


async def _always() -> bool:
    return True


class Search:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        source: Source,
        tables: SearchTables,
        config: SearchConfig,
        answers: Answers,
        budget: Budget,
        ai: AI | None,  # None: it is turned off
        clock: Callable[[], datetime],
    ) -> None:
        self._sessions = sessions
        self._source = source
        self._tables = tables
        self._config = config
        self._answers = answers
        self._budget = budget
        self._ai = ai
        self._clock = clock

    async def sentence(
        self,
        text: str,
        given: Mapping[str, Any] | None = None,
        *,
        may_use_ai: Allowed = _always,
    ) -> Found:
        """`given` are filters that were chosen beside the sentence: they win over it, and choices
        of which there can be several are added to those that it names.
        `may_use_ai` is asked only when a new answer of the AI is needed."""
        today = self._clock().astimezone(UTC).date()
        filters = self._config.filters
        async with self._sessions() as session:
            resolve = await self._source.resolver(session)
        reading = await read_by_rules(text, filters, resolve, today, self._config.ignored_words)
        saved, needs = Saved(), _Needs(False, False)
        if reading.words:  # else the rules have understood all of it
            saved = await self._answers.get(text, today)
            wants_reading = len(text.split()) > _SHORT or _NO_SPACES.search(text) is not None
            needs = _Needs(wants_reading and saved.reading is None, saved.vector is None)
            saved = await self._asked(text, saved, needs, may_use_ai)
            if saved.reading is not None:
                reading = await checked(
                    saved.reading, text, filters, resolve, today, left=reading.words
                )
        mode: Mode = "full"
        if needs.vector and saved.vector is None:
            mode = "words_only"
        elif needs.reading and saved.reading is None:
            mode = "no_reading"
        given = given or {}
        reading = replace(
            reading,
            filters=_with_chosen(filters, reading.filters, given),
            ignored=tuple(name for name in reading.ignored if name not in given),
        )
        # With other filters beside it, they can be why nothing fits.
        note = None if given else text
        return await self._found(reading, saved.vector, mode, note=note)

    async def exact(
        self, words: str, filters: Mapping[str, Any], *, may_use_ai: Allowed = _always
    ) -> Found:
        """What a sentence was understood as, after the visitor changed it. Nothing is read
        again: a filter that was taken away must not come back."""
        reading, saved = Reading(dict(filters), words), Saved()
        mode: Mode = "full"
        if self._looked_for(words):
            saved = await self._answers.get(words, self._clock().astimezone(UTC).date())
            if saved.vector is None:
                saved = await self._asked(words, saved, _Needs(False, True), may_use_ai)
                mode = "full" if saved.vector is not None else "words_only"
        return await self._found(reading, saved.vector, mode)

    def _looked_for(self, words: str) -> str:
        return to_look_for(words, self._config.ignored_words)

    # --- the AI ---------------------------------------------------------------------------

    async def _asked(self, text: str, saved: Saved, needs: _Needs, may_use_ai: Allowed) -> Saved:
        """With what was missing, as far as the AI gives it. No session is open meanwhile."""
        ai, today = self._ai, self._clock().astimezone(UTC).date()
        if ai is None or not (needs.reading or needs.vector) or not await may_use_ai():
            return saved
        to_read = ai.reader.neurons(text, self._config.filters, today) if needs.reading else 0
        to_embed = estimated_neurons(ai.embedder.model, [text]) if needs.vector else 0
        ask_reader = needs.reading and await self._budget.take(to_read)
        ask_embedder = needs.vector and await self._budget.take(to_embed)

        async def read() -> dict[str, Any] | None:
            return await ai.reader.read(text, self._config.filters, today) if ask_reader else None

        async def embed_once() -> list[float]:
            return (await ai.embedder.embed([text], query=True))[0]

        async def embed_again() -> list[float]:
            # If the first call answers just now, 0.01 neurons too many can stay counted.
            if not await self._budget.take(to_embed):
                raise AIUnavailable("no budget for a second call")
            try:
                return await embed_once()
            except AINotAsked:
                await self._not_vital(self._budget.give_back(to_embed), "budget")
                raise

        async def embed() -> list[float] | None:
            if not ask_embedder:
                return None
            return await first_answer(
                embed_once,
                embed_again,
                after=self._config.embed_again_after,
                within=self._config.embed_within,
            )

        reading, vector = await asyncio.gather(
            self._or_none(read, ai.reader.model, to_read),
            self._or_none(embed, ai.embedder.model, to_embed),
        )
        if reading is not None or vector is not None:
            await self._not_vital(
                self._answers.save(text, today, reading=reading, vector=vector), "save"
            )
        return Saved(
            reading if reading is not None else saved.reading,
            vector if vector is not None else saved.vector,
        )

    async def _or_none[T](
        self, ask: Callable[[], Awaitable[T | None]], model: Model, neurons: float
    ) -> T | None:
        asked_at = self._clock()
        try:
            return await ask()
        except AIBudgetSpent:
            log.warning("search_budget_spent", model=model.name)
            await self._not_vital(self._budget.spent(asked_at), "budget")
        except AINotAsked:
            log.warning("search_ai_failed", model=model.name, reason="not asked")
            await self._not_vital(self._budget.give_back(neurons), "budget")
        except AIUnavailable as exc:
            log.warning("search_ai_failed", model=model.name, reason=str(exc))
        except Exception as exc:
            # The class only: a message can hold the sentence.
            log.error("search_ai_broke", model=model.name, error_type=type(exc).__name__)
        return None

    # --- the lists ------------------------------------------------------------------------

    async def _found(
        self,
        reading: Reading,
        vector: Sequence[float] | None,
        mode: Mode,
        *,
        note: str | None = None,
    ) -> Found:
        """`note` is the sentence, to note with its saved answer whether it found something."""
        words, filters = self._looked_for(reading.words), reading.filters
        where = (self._source, self._tables, self._config.embedder)
        async with self._sessions() as session:
            if not words:
                hits = await allowed_only(session, self._source, filters)
                found = Found(merged([hits]), reading, mode)
            else:
                with_words = await by_words(session, *where, words, filters)
                enough = self._config.min_closeness
                near = await by_meaning(session, *where, vector, filters, enough) if vector else []
                close = [hit for hit in near if hit.score >= enough]
                closest: list[Hit] = []
                if not with_words and not close:
                    closest = near
                    if not near and filters:  # at least they fit those
                        closest = await allowed_only(session, self._source, filters, _CLOSEST)
                ids = merged([with_words, close]) or merged([closest[:_CLOSEST]])
                found = Found(ids[:LIMIT], reading, mode, closest_only=bool(closest))
        await self._not_vital(self._counted(note, found), "count")
        return found

    async def _counted(self, sentence: str | None, found: Found) -> None:
        nothing = found.closest_only or not found.ids
        today = self._clock().astimezone(UTC).date()
        if sentence is not None:
            await self._answers.used(sentence, today, 0 if nothing else len(found.ids))
        await self._budget.count(
            searches=1, without_ai=int(found.mode != "full"), found_nothing=int(nothing)
        )

    @staticmethod
    async def _not_vital(work: Awaitable[Any], what: str) -> None:
        """The visitor gets the answer whether this works or not."""
        try:
            await work
        except Exception as exc:
            log.error("search_note_failed", what=what, error_type=type(exc).__name__)
