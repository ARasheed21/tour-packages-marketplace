"""What the core needs from outside."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import date
from typing import Any, Protocol

import httpx
from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession

from app.search.types import Document, Filter, Model

# (filter, text) -> the project's own key for that name, or None
Resolve = Callable[[str, str], Awaitable[str | None]]


class AIUnavailable(Exception):
    """Slow, down, refused or unreadable. Never holds the visitor's sentence: errors get logged."""


class AINotAsked(AIUnavailable):
    """The call was not made, so it has used nothing of the allowance."""


class AIBudgetSpent(AIUnavailable):
    """The free allowance of the day is used up. It starts again at 00:00 UTC."""


class Embedder(Protocol):
    @property
    def model(self) -> Model: ...

    @property
    def dimensions(self) -> int: ...

    async def embed(self, texts: Sequence[str], *, query: bool) -> list[list[float]]: ...


class SentenceReader(Protocol):
    @property
    def model(self) -> Model: ...

    async def read(
        self, sentence: str, filters: Sequence[Filter], today: date
    ) -> dict[str, Any]: ...

    def neurons(self, sentence: str, filters: Sequence[Filter], today: date) -> float:
        """What reading it will use of the budget, rather too much than too little."""
        ...


class HttpClient(Protocol):
    async def request(
        self, method: str, url: str, *, safe: bool = False, **kwargs: Any
    ) -> httpx.Response: ...


class Source(Protocol):
    """The project's items: what is in the index comes from here."""

    @property
    def collection(self) -> str: ...

    @property
    def language(self) -> str: ...  # a text search configuration of PostgreSQL, as "english"

    def current(self) -> Select[tuple[str, str]]:
        """`doc_id` and `fingerprint` of everything that belongs in the index. The fingerprint is
        an md5 over the texts that `documents` uses, worked out by the database, so that looking
        for changes doesn't send all texts here."""
        ...

    async def documents(self, session: AsyncSession, ids: Sequence[str]) -> list[Document]: ...

    def allowed(self, filters: Mapping[str, Any]) -> Select[str, int]:
        """`doc_id` and `preferred` (see `Hit`) of everything that may be shown now for these
        filters, in the order to show it when there is nothing else to go by. Every list of
        results is joined to it, so the AI and the index never decide what is shown."""
        ...

    async def resolver(self, session: AsyncSession) -> Resolve:
        """Finds the project's own names, for the filters of the kind `lookup`. It reads them
        here and not later: it is asked for every word of a sentence, and without a connection."""
        ...
