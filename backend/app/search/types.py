from dataclasses import dataclass
from typing import Any, Literal

FilterKind = Literal["at_most", "at_least", "one_of", "any_of", "lookup", "month"]


@dataclass(frozen=True)
class Choice:
    key: str
    label: str
    words: tuple[str, ...] = ()  # other ways to say it


@dataclass(frozen=True)
class Filter:
    """One thing a visitor may ask for. The project lists them; the core reads them."""

    name: str
    kind: FilterKind
    hint: str  # one line for the reading model
    choices: tuple[Choice, ...] = ()  # one_of, any_of
    # Only when the sentence holds one of the choice's words, or the looked up text itself.
    named_only: bool = False

    # at_most and at_least. A number counts when one of `units` stands beside it, or when it has
    # nothing beside it and follows one of `before`. Beside one of `other_units` it never counts.
    units: tuple[str, ...] = ()
    other_units: tuple[str, ...] = ()
    before: tuple[str, ...] = ()
    multiples: tuple[tuple[str, int], ...] = ()  # ("week", 7): "2 weeks" is 14, "a week" is 7
    # A number without "at least" or "at most" means this one. For a pair, say so of one only.
    plain: bool = True
    low: float = 0
    high: float = float("inf")
    whole: bool = False
    # The filter for the other end of the same range: "max_price" for "min_price".
    other_end: str | None = None


@dataclass(frozen=True)
class Reading:
    """What a sentence asks for. `words` is what is left to look for in the texts. `ignored` names
    the filters that got a number we can't use, such as a price in another currency."""

    filters: dict[str, Any]
    words: str
    ignored: tuple[str, ...] = ()


@dataclass(frozen=True)
class Hit:
    """One item in a list of results. `preferred`: how many of the wishes that a filter doesn't
    insist on it is known to have."""

    doc_id: str
    score: float
    preferred: int = 0


@dataclass(frozen=True)
class Document:
    doc_id: str
    title: str
    keywords: str
    text: str


@dataclass(frozen=True)
class Model:
    name: str
    neurons_in: float  # per million tokens
    neurons_out: float = 0.0
