"""What the core needs from outside."""

from collections.abc import Sequence
from datetime import date
from typing import Any, Protocol

import httpx
from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession

from app.search.types import Document, Filter, Model


class AIUnavailable(Exception):
    """Slow, down, refused or unreadable. Never holds the visitor's sentence: errors get logged."""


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
