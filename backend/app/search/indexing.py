"""Keeps the index in step with the project's items.

An entry gets its words when the item is new or changed, without any AI. Its numbers from the
embedder, for search by meaning, come later from `EmbedStep`: null means still to do.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import monotonic
from typing import Any

import structlog
from sqlalchemy import (
    ColumnElement,
    and_,
    bindparam,
    cast,
    delete,
    func,
    literal,
    literal_column,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import REGCONFIG, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.search.budget import Budget, estimated_neurons
from app.search.ports import AIBudgetSpent, AIUnavailable, Embedder, Source
from app.search.tables import SearchTables
from app.search.texts import parts, pieces
from app.search.types import Model

log = structlog.get_logger()

Sessions = async_sessionmaker[AsyncSession]

BATCH = 16  # texts in one call
_REMOVED_AT_ONCE = 1_000  # entries
LEASE = timedelta(minutes=5)  # a worker that dies gives its entries back after this


@dataclass(frozen=True)
class Progress:
    done: int
    next_due: datetime | None


class Index:
    def __init__(self, source: Source, tables: SearchTables, models: Sequence[Model]) -> None:
        self.source = source
        self.entries = tables.entries
        self.models = [model.name for model in models]

    def ours(self) -> ColumnElement[bool]:
        c = self.entries.c
        return and_(c.collection == self.source.collection, c.model.in_(self.models))

    async def lock(self, session: AsyncSession) -> None:
        """Until the transaction ends, the only one that waits for entries. Some callers handle
        one item after the other in a transaction, in any order, and would deadlock."""
        name = f"search:{self.source.collection}"
        await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(name, 0))))

    async def mark(self, session: AsyncSession, ids: Sequence[str]) -> int:
        """Make the entries of these items right: with new words where a text changed, and gone
        where the item no longer belongs in the index. Returns how many items are in it."""
        await self.lock(session)
        # The fingerprints first. If a text changes in between, its entries have the new text and
        # the old fingerprint, and the next comparison finds that. The other way round it wouldn't.
        fingerprints = await self.fingerprints(session, ids)
        documents = await self.source.documents(session, sorted(fingerprints))
        rows, kept = [], []
        for doc in documents:
            texts = pieces(doc.text)
            kept += [(doc.doc_id, part) for part in range(len(texts))]
            rows += [
                {
                    "p_model": model,
                    "p_doc_id": doc.doc_id,
                    "p_part": part,
                    "p_fingerprint": fingerprints[doc.doc_id],
                    "p_title": doc.title,
                    "p_keywords": doc.keywords,
                    "p_text": text,
                }
                for model in self.models
                for part, text in enumerate(texts)
            ]
        c = self.entries.c
        if rows:
            await session.execute(self._upsert(), rows)
        await session.execute(
            delete(self.entries).where(
                self.ours(), c.doc_id.in_(ids), tuple_(c.doc_id, c.part).not_in(kept)
            )
        )
        return len(documents)

    async def fingerprints(self, session: AsyncSession, ids: Sequence[str]) -> dict[str, str]:
        now = self.source.current().subquery()
        rows = await session.execute(
            select(now.c.doc_id, now.c.fingerprint).where(now.c.doc_id.in_(ids))
        )
        return {row.doc_id: row.fingerprint for row in rows}

    def _upsert(self) -> Any:
        """An entry whose text is the same stays as it is, with its numbers."""
        config = cast(literal(self.source.language), REGCONFIG)

        def words(name: str, weight: str) -> ColumnElement[Any]:
            return func.setweight(
                func.to_tsvector(config, bindparam(name)), literal_column(f"'{weight}'")
            )

        stmt = insert(self.entries).values(
            collection=self.source.collection,
            model=bindparam("p_model"),
            doc_id=bindparam("p_doc_id"),
            part=bindparam("p_part"),
            fingerprint=bindparam("p_fingerprint"),
            words=words("p_title", "A")
            .op("||")(words("p_keywords", "B"))
            .op("||")(words("p_text", "C")),
        )
        return stmt.on_conflict_do_update(
            index_elements=["collection", "model", "doc_id", "part"],
            set_={
                "fingerprint": stmt.excluded.fingerprint,
                "words": stmt.excluded.words,
                "embedding": None,
                "attempts": 0,
                "next_try_at": func.now(),
            },
            where=self.entries.c.fingerprint != stmt.excluded.fingerprint,
        )

    async def compare(self, sessions: Sessions, limit: int = 50, seconds: float = 10.0) -> int:
        """Find what is new, changed or gone, whoever changed it, and put the index right. It
        goes on in rounds of `limit` items while there is time. Returns how many it changed."""
        deadline = monotonic() + seconds
        changed = 0
        while True:
            async with sessions() as session, session.begin():
                gone, more = await self._remove_gone(session)
            changed += gone
            if not more or monotonic() >= deadline:
                break
        while True:
            async with sessions() as session, session.begin():
                stale = await self._stale(session, limit)
                if stale:
                    await self.mark(session, stale)
            changed += len(stale)
            if len(stale) < limit or monotonic() >= deadline:
                return changed

    async def _remove_gone(self, session: AsyncSession) -> tuple[int, bool]:
        """Also the entries of a model that is no longer in use. Returns how many items lost
        entries, and whether there may be more. Looked up first and then deleted by their keys: in
        one statement PostgreSQL can choose a plan that is slow for a table that grew quickly."""
        c = self.entries.c
        now = self.source.current().subquery()
        gone = (
            select(c.model, c.doc_id, c.part)
            .where(
                c.collection == self.source.collection,
                or_(c.model.not_in(self.models), c.doc_id.not_in(select(now.c.doc_id))),
            )
            .limit(_REMOVED_AT_ONCE)
            .with_for_update(skip_locked=True)
        )
        keys = [tuple(row) for row in await session.execute(gone)]
        if keys:
            await session.execute(
                delete(self.entries).where(
                    c.collection == self.source.collection,
                    tuple_(c.model, c.doc_id, c.part).in_(keys),
                )
            )
        return len({doc_id for _, doc_id, _ in keys}), len(keys) == _REMOVED_AT_ONCE

    async def _stale(self, session: AsyncSession, limit: int) -> Sequence[str]:
        """Items without entries for every model, or with an entry of another text. The database
        compares: their texts are read only when they changed."""
        c = self.entries.c
        now = self.source.current().subquery()
        known = (
            select(
                c.doc_id,
                func.min(c.fingerprint).label("lowest"),
                func.max(c.fingerprint).label("highest"),
                func.count(c.model.distinct()).label("models"),
            )
            .where(self.ours())
            .group_by(c.doc_id)
            .subquery()
        )
        stmt = (
            select(now.c.doc_id)
            .outerjoin(known, known.c.doc_id == now.c.doc_id)
            .where(
                or_(
                    known.c.doc_id.is_(None),
                    known.c.lowest != now.c.fingerprint,
                    known.c.highest != now.c.fingerprint,
                    known.c.models != len(self.models),
                )
            )
            .order_by(now.c.doc_id)
            .limit(limit)
        )
        return (await session.scalars(stmt)).all()


@dataclass(frozen=True)
class _Work:
    doc_id: str
    part: int
    fingerprint: str
    attempts: int
    text: str


class EmbedStep:
    """Asks the embedder for the numbers that are missing, one call per run and model. No
    connection is held during the call."""

    def __init__(
        self,
        index: Index,
        embedders: Sequence[Embedder],
        budget: Budget,
        *,
        delay: Callable[[int], timedelta],  # after failed attempt number 1, 2, ...
        clock: Callable[[], datetime],
    ) -> None:
        self._index = index
        self._entries = index.entries
        self._embedders = embedders
        self._budget = budget
        self._delay = delay
        self._clock = clock

    async def run(self, sessions: Sessions) -> Progress:
        done = 0
        for embedder in self._embedders:
            done += await self._one_call(sessions, embedder)
        async with sessions() as session:
            c = self._entries.c
            stmt = select(func.min(c.next_try_at)).where(self._index.ours(), c.embedding.is_(None))
            return Progress(done, await session.scalar(stmt))

    async def _one_call(self, sessions: Sessions, embedder: Embedder) -> int:
        model = embedder.model
        async with sessions() as session, session.begin():
            work, outdated = await self._claim(session, model)
        if outdated:
            async with sessions() as session, session.begin():
                await self._index.mark(session, outdated)
        # Those aren't counted as done, or this would run without a pause while a deploy has two
        # versions side by side that make different texts of the same tour.
        if not work:
            return 0
        texts, asked_at = [w.text for w in work], self._clock()
        if not await self._budget.take(estimated_neurons(model, texts), indexing=True):
            await self._wait_until(sessions, model, self._budget.next_day())
            return 0
        try:
            vectors = await embedder.embed(texts, query=False)
        except AIBudgetSpent:
            log.warning("search_budget_spent", model=model.name)
            await self._wait_until(sessions, model, await self._budget.spent(asked_at))
            return 0
        except AIUnavailable as exc:
            log.warning("search_embedding_failed", model=model.name, reason=str(exc))
            await self._try_later(sessions, model, work)
            return 0
        async with sessions() as session, session.begin():
            await self._index.lock(session)
            await session.execute(
                self._of_one(model).values(embedding=bindparam("p_embedding")),
                [self._key(w) | {"p_embedding": v} for w, v in zip(work, vectors, strict=True)],
            )
        return len(work)

    async def _claim(self, session: AsyncSession, model: Model) -> tuple[list[_Work], list[str]]:
        """What to ask the model about, and the items whose text is no longer the one of their
        entries. New ones first. One that failed before is asked alone, so that a text which the
        model always refuses doesn't take others with it."""
        c, now = self._entries.c, self._clock()
        stmt = (
            select(c.doc_id, c.part, c.fingerprint, c.attempts)
            .where(
                c.collection == self._index.source.collection,
                c.model == model.name,
                c.embedding.is_(None),
                c.next_try_at <= now,
            )
            .order_by(c.attempts, c.next_try_at, c.doc_id, c.part)
            .limit(BATCH)
            .with_for_update(skip_locked=True)
        )
        rows = (await session.execute(stmt)).all()
        if not rows:
            return [], []
        fresh = [r for r in rows if r.attempts == 0]
        rows = sorted(fresh or rows[:1], key=lambda r: (r.doc_id, r.part))
        await session.execute(
            update(self._entries)
            .where(
                c.collection == self._index.source.collection,
                c.model == model.name,
                tuple_(c.doc_id, c.part).in_([(r.doc_id, r.part) for r in rows]),
            )
            .values(next_try_at=now + LEASE)
        )
        ids = sorted({r.doc_id for r in rows})
        # The texts first: a fingerprint that is still the entry's after that is theirs.
        texts = {d.doc_id: parts(d) for d in await self._index.source.documents(session, ids)}
        current = await self._index.fingerprints(session, ids)
        work, outdated = [], set()
        for r in rows:
            if current.get(r.doc_id) == r.fingerprint and r.part < len(texts.get(r.doc_id, ())):
                text = texts[r.doc_id][r.part]
                work.append(_Work(r.doc_id, r.part, r.fingerprint, r.attempts, text))
            else:
                outdated.add(r.doc_id)
        return work, sorted(outdated)

    def _of_one(self, model: Model) -> Any:
        """Only while its text is the same and nobody else was faster."""
        c = self._entries.c
        return update(self._entries).where(
            c.collection == self._index.source.collection,
            c.model == model.name,
            c.doc_id == bindparam("p_doc_id"),
            c.part == bindparam("p_part"),
            c.fingerprint == bindparam("p_fingerprint"),
            c.embedding.is_(None),
        )

    @staticmethod
    def _key(work: _Work) -> dict[str, Any]:
        return {
            "p_doc_id": work.doc_id,
            "p_part": work.part,
            "p_fingerprint": work.fingerprint,
        }

    async def _try_later(self, sessions: Sessions, model: Model, work: Sequence[_Work]) -> None:
        now = self._clock()
        later = [
            {"p_attempts": w.attempts + 1, "p_next": now + self._delay(w.attempts + 1)}
            for w in work
        ]
        async with sessions() as session, session.begin():
            await self._index.lock(session)
            await session.execute(
                self._of_one(model).values(
                    attempts=bindparam("p_attempts"), next_try_at=bindparam("p_next")
                ),
                [self._key(w) | v for w, v in zip(work, later, strict=True)],
            )

    async def _wait_until(self, sessions: Sessions, model: Model, moment: datetime) -> None:
        """All of them: asking for each would only hear the same."""
        c = self._entries.c
        async with sessions() as session, session.begin():
            waiting = (
                select(c.doc_id, c.part)
                .where(
                    c.collection == self._index.source.collection,
                    c.model == model.name,
                    c.embedding.is_(None),
                    c.next_try_at < moment,
                )
                .with_for_update(skip_locked=True)
            )
            await session.execute(
                update(self._entries)
                .where(
                    c.collection == self._index.source.collection,
                    c.model == model.name,
                    tuple_(c.doc_id, c.part).in_(waiting),
                )
                .values(next_try_at=moment)
            )
