"""The lists that a search merges. Each one is joined to what the project allows for the filters,
in the same statement, so nothing else can be in it."""

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Float,
    FromClause,
    Select,
    Text,
    case,
    cast,
    desc,
    func,
    literal,
    literal_column,
    select,
)
from sqlalchemy.dialects.postgresql import REGCONFIG, TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from app.search.ports import Source
from app.search.tables import HalfVec, SearchTables
from app.search.types import Hit, Model

LIMIT = 50


async def by_words(
    session: AsyncSession,
    source: Source,
    tables: SearchTables,
    model: Model,
    words: str,
    filters: Mapping[str, Any],
    limit: int = LIMIT,
) -> list[Hit]:
    """Items that hold any of the words, best first. Asking for all of them would miss the camp
    that says "children welcome" when someone looks for a family camp."""
    c = tables.entries.c
    asked = _any_of(source.language, words.replace("\x00", " "))
    score = func.max(func.ts_rank(c.words, asked))
    stmt = _joined(source, tables, model, filters, score).where(c.words.op("@@")(asked))
    stmt = stmt.order_by(desc("preferred"), score.desc(), c.doc_id)
    return await _hits(session, stmt.limit(limit))


async def by_meaning(
    session: AsyncSession,
    source: Source,
    tables: SearchTables,
    model: Model,
    vector: Sequence[float],
    filters: Mapping[str, Any],
    min_closeness: float,
    limit: int = LIMIT,
) -> list[Hit]:
    """The nearest items. The score is their closeness: 1 for the same direction, 0 for none.
    Preferred ones don't push others out of the list unless they are near enough themselves."""
    c = tables.entries.c
    asked = cast(literal(vector, HalfVec(len(vector))), HalfVec(len(vector)))
    distance = func.min(c.embedding.op("<=>", return_type=Float())(asked))
    stmt = _joined(source, tables, model, filters, 1 - distance).where(c.embedding.is_not(None))
    preferred: ColumnElement[int] = func.max(literal_column("allowed.preferred"))
    near_enough = case((1 - distance >= min_closeness, preferred), else_=-1)
    return await _hits(session, stmt.order_by(near_enough.desc(), distance, c.doc_id).limit(limit))


async def allowed_only(
    session: AsyncSession, source: Source, filters: Mapping[str, Any], limit: int = LIMIT
) -> list[Hit]:
    """When a sentence holds filters and nothing else to look for."""
    rows = await session.execute(source.allowed(filters).limit(limit))
    return [Hit(row.doc_id, 0.0, row.preferred) for row in rows]


def _any_of(language: str, words: str) -> ColumnElement[Any]:
    """The words as a query, joined with "or". PostgreSQL finds the words and they go back to it
    in quotes, so no sign that someone typed means anything. NULL, which finds nothing, when only
    words like "the" are there."""
    vector = func.to_tsvector(cast(literal(language), REGCONFIG), literal(words, Text))
    word = func.unnest(func.tsvector_to_array(vector)).column_valued("word")
    quoted = func.replace(func.replace(word, "\\", "\\\\"), "'", "''")
    joined = func.string_agg(literal("'").op("||")(quoted).op("||")("'"), " | ")
    return select(cast(joined, TSQUERY)).scalar_subquery()


def _joined(
    source: Source,
    tables: SearchTables,
    model: Model,
    filters: Mapping[str, Any],
    score: ColumnElement[Any],
) -> Select[Any]:
    """One row per item with its best part."""
    entries = tables.entries
    allowed: FromClause = source.allowed(filters).order_by(None).subquery("allowed")
    return (
        select(
            entries.c.doc_id,
            score.label("score"),
            func.max(allowed.c.preferred).label("preferred"),
        )
        .join(allowed, allowed.c.doc_id == entries.c.doc_id)
        .where(entries.c.collection == source.collection, entries.c.model == model.name)
        .group_by(entries.c.doc_id)
    )


async def _hits(session: AsyncSession, stmt: Select[Any]) -> list[Hit]:
    """Best match first. The limit was filled with preferred items first, or they would be missing
    from a long list."""
    hits = [Hit(r.doc_id, float(r.score), r.preferred) for r in await session.execute(stmt)]
    return sorted(hits, key=lambda hit: (-hit.score, hit.doc_id))
