"""How much of the day's free AI allowance is used. Taken before a call, by an estimate that is
rather too high: a call that fails may still have used some."""

import math
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_UP, Decimal

from sqlalchemy import func, literal, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.search.tables import SearchTables
from app.search.types import Model

Sessions = async_sessionmaker[AsyncSession]

_BYTES_PER_TOKEN = 3  # about 4 in English, and 3 to 5 in Arabic
_TOKENS_AROUND_A_TEXT = 20
_AROUND_MIDNIGHT = timedelta(minutes=5)


def _midnight(moment: datetime) -> datetime:
    return moment.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def estimated_neurons(model: Model, texts: Sequence[str], tokens_out: int = 0) -> float:
    tokens_in = sum(
        math.ceil(len(text.encode()) / _BYTES_PER_TOKEN) + _TOKENS_AROUND_A_TEXT for text in texts
    )
    return (tokens_in * model.neurons_in + tokens_out * model.neurons_out) / 1_000_000


class Budget:
    def __init__(
        self,
        sessions: Sessions,
        tables: SearchTables,
        search_limit: float,
        day_limit: float,
        clock: Callable[[], datetime],
    ) -> None:
        self._sessions = sessions
        self._usage = tables.usage
        self._search_limit = search_limit  # the rest of the day's is kept for indexing
        self._day_limit = day_limit
        self._clock = clock

    def _today(self) -> date:
        return self._clock().astimezone(UTC).date()

    async def take(self, neurons: float, *, indexing: bool = False) -> bool:
        """Whether this call may be made. One statement, so that many at once can't go over."""
        used = self._usage.c.neurons
        amount = Decimal(neurons).quantize(Decimal("0.01"), ROUND_UP)
        limit = Decimal(self._day_limit if indexing else self._search_limit)
        if amount > limit:
            return False
        stmt = insert(self._usage).values(day=self._today(), neurons=amount)
        stmt = stmt.on_conflict_do_update(
            index_elements=["day"],
            set_={"neurons": used + stmt.excluded.neurons},
            where=used + stmt.excluded.neurons <= limit,
        )
        async with self._sessions() as session, session.begin():
            row = await session.execute(stmt.returning(literal(1)))
            return row.first() is not None

    async def give_back(self, neurons: float) -> None:
        """Of a call that was allowed and then not made."""
        used, amount = self._usage.c.neurons, Decimal(neurons).quantize(Decimal("0.01"), ROUND_UP)
        stmt = update(self._usage).where(self._usage.c.day == self._today())
        async with self._sessions() as session, session.begin():
            await session.execute(stmt.values(neurons=func.greatest(used - amount, 0)))

    def next_day(self) -> datetime:
        """When there is an allowance again. A minute late, for a clock ahead of the provider's."""
        return _midnight(self._clock()) + timedelta(days=1, minutes=1)

    async def spent(self, asked_at: datetime) -> datetime:
        """The provider says that nothing is left, whatever we counted. Returns when to ask
        again. Just after midnight it may still mean the day before."""
        midnight = _midnight(asked_at)
        if asked_at - midnight < _AROUND_MIDNIGHT:
            return asked_at + 2 * _AROUND_MIDNIGHT
        limit = Decimal(self._day_limit)
        stmt = insert(self._usage).values(day=midnight.date(), neurons=limit)
        stmt = stmt.on_conflict_do_update(
            index_elements=["day"],
            set_={"neurons": func.greatest(self._usage.c.neurons, stmt.excluded.neurons)},
        )
        async with self._sessions() as session, session.begin():
            await session.execute(stmt)
        return midnight + timedelta(days=1, minutes=1)

    async def count(
        self, *, searches: int = 0, without_ai: int = 0, found_nothing: int = 0
    ) -> None:
        counts = {"searches": searches, "without_ai": without_ai, "found_nothing": found_nothing}
        stmt = insert(self._usage).values(day=self._today(), **counts)
        stmt = stmt.on_conflict_do_update(
            index_elements=["day"],
            set_={name: self._usage.c[name] + stmt.excluded[name] for name in counts},
        )
        async with self._sessions() as session, session.begin():
            await session.execute(stmt)
