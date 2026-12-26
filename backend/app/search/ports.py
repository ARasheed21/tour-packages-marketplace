"""What the core needs from outside."""

from collections.abc import Sequence
from datetime import date
from typing import Any, Protocol

import httpx

from app.search.types import Filter, Model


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
