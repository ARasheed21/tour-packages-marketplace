"""The AI's answers about a sentence, kept for `retention.ANSWER_DAYS`, without who typed it."""

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.search.reading import normalised
from app.search.tables import SearchTables
from app.search.types import Model

# An email address, or a phone number with or without spaces in it.
_PERSONAL = re.compile(r"\S@\S|\d(?:[ ().+-]{0,3}\d){7}")


def may_be_kept(sentence: str) -> bool:
    return _PERSONAL.search(normalised(sentence)) is None


@dataclass(frozen=True)
class Saved:
    reading: dict[str, Any] | None = None  # as the model gave it: it is checked at every use
    vector: list[float] | None = None


class Answers:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        tables: SearchTables,
        models: Sequence[Model],
        version: str,
    ) -> None:
        """`version` stands for everything else that decides an answer, as the instructions."""
        self._sessions = sessions
        self._table = tables.answers
        self._made_by = [*(model.name for model in models), version]

    def _key(self, sentence: str, today: date) -> str:
        """The month too: "next month" is another one then."""
        parts = [normalised(sentence), *self._made_by, f"{today:%Y-%m}"]
        return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()

    async def get(self, sentence: str, today: date) -> Saved:
        c = self._table.c
        stmt = select(c.reading, c.embedding).where(c.key == self._key(sentence, today))
        async with self._sessions() as session:
            row = (await session.execute(stmt)).first()
        return Saved() if row is None else Saved(row.reading, row.embedding)

    async def save(
        self,
        sentence: str,
        today: date,
        *,
        reading: Mapping[str, Any] | None = None,
        vector: Sequence[float] | None = None,
    ) -> None:
        """What is given is added to what is there."""
        if not may_be_kept(sentence):
            return
        stmt = insert(self._table).values(
            key=self._key(sentence, today),
            sentence=normalised(sentence),
            reading=None if reading is None else _storable(reading),
            embedding=vector,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["key"],
            set_={
                name: func.coalesce(stmt.excluded[name], self._table.c[name])
                for name in ("reading", "embedding")
            },
        )
        async with self._sessions() as session, session.begin():
            await session.execute(stmt)

    async def used(self, sentence: str, today: date, results: int) -> None:
        c = self._table.c
        stmt = (
            update(self._table)
            .where(c.key == self._key(sentence, today))
            .values(hits=c.hits + 1, results=results, last_used_at=func.now())
        )
        async with self._sessions() as session, session.begin():
            await session.execute(stmt)


def _storable(value: Any) -> Any:
    """Without NUL and half characters: PostgreSQL can't hold them, a model can write them."""
    if isinstance(value, str):
        return re.sub(r"[\x00\ud800-\udfff]", "", value)
    if isinstance(value, Mapping):
        return {_storable(k): _storable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_storable(v) for v in value]
    return value
