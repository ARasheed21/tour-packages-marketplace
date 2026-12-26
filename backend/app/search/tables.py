"""The core's three tables. A project adds them to its own metadata, so its migrations and its
checks see them."""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import (
    CHAR,
    Column,
    Date,
    DateTime,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Table,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.engine import Dialect
from sqlalchemy.types import UserDefinedType


class HalfVec(UserDefinedType[list[float]]):
    """pgvector's `halfvec(n)`: n numbers of 2 bytes each. Sent and read as text, "[0.1,0.2]"."""

    cache_ok = True

    def __init__(self, dimensions: int | None = None) -> None:
        self.dimensions = int(dimensions) if dimensions is not None else None

    def get_col_spec(self, **_: Any) -> str:
        return "halfvec" if self.dimensions is None else f"halfvec({self.dimensions})"

    def bind_processor(self, dialect: Dialect) -> Callable[[Any], str | None]:
        def written(value: Sequence[float] | None) -> str | None:
            if value is None:
                return None
            if not all(math.isfinite(n) for n in value):
                raise ValueError("a vector holds finite numbers only")
            return "[" + ",".join(f"{n:.6g}" for n in value) + "]"

        return written

    def result_processor(self, dialect: Dialect, coltype: Any) -> Callable[[Any], Any]:
        def read(value: str | None) -> list[float] | None:
            return None if value is None else [float(n) for n in value.strip("[]").split(",")]

        return read


# So that reading a database's columns, as Alembic does, knows the type.
ischema_names.setdefault("halfvec", HalfVec)


@dataclass(frozen=True)
class SearchTables:
    entries: Table
    answers: Table
    usage: Table


def define_tables(metadata: MetaData, dimensions: int) -> SearchTables:
    """`dimensions` is how many numbers the embedders give. Another number needs a migration."""
    now = func.now()
    entries = Table(
        "search_entries",
        metadata,
        Column("collection", String(40), primary_key=True),
        Column("model", String(80), primary_key=True),
        Column("doc_id", Text, primary_key=True),
        Column("part", SmallInteger, primary_key=True, autoincrement=False),
        # Of the whole item's texts. Different from the source's: the item has changed.
        Column("fingerprint", CHAR(32), nullable=False),
        Column("words", TSVECTOR, nullable=False),
        Column("embedding", HalfVec(dimensions)),  # null: still to do
        Column("attempts", Integer, nullable=False, server_default="0"),
        Column("next_try_at", DateTime(timezone=True), nullable=False, server_default=now),
        Index("ix_search_entries_words", "words", postgresql_using="gin"),
        Index(
            "ix_search_entries_to_do",
            "next_try_at",
            postgresql_where=text("embedding IS NULL"),
        ),
    )
    answers = Table(
        "search_answers",
        metadata,
        Column("key", CHAR(64), primary_key=True),
        Column("sentence", String(200), nullable=False),
        Column("reading", JSONB(none_as_null=True)),
        Column("embedding", HalfVec(dimensions)),
        Column("results", Integer),
        Column("hits", Integer, nullable=False, server_default="0"),
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=now),
        Column("last_used_at", DateTime(timezone=True), nullable=False, server_default=now),
        Index("ix_search_answers_created_at", "created_at"),
    )
    usage = Table(
        "search_usage",
        metadata,
        Column("day", Date, primary_key=True),  # UTC, as the provider counts
        Column("neurons", Numeric(10, 2), nullable=False, server_default="0"),
        Column("searches", Integer, nullable=False, server_default="0"),
        Column("without_ai", Integer, nullable=False, server_default="0"),
        Column("found_nothing", Integer, nullable=False, server_default="0"),
    )
    return SearchTables(entries, answers, usage)
