"""How good a search is, measured with searches whose right answers were written down before."""

from collections.abc import Collection, Mapping, Sequence
from typing import Any

from app.search.types import Reading


def found_in_first(ranked: Sequence[str], right: Collection[str], n: int = 5) -> bool:
    """Whether one of the right items is among the first `n`."""
    return any(doc_id in right for doc_id in ranked[:n])


def reading_is_right(got: Reading, want: Mapping[str, Any]) -> bool:
    """Every filter that was asked for, with its value, and no other. The order of a list does not
    matter."""

    def same(filters: Mapping[str, Any]) -> dict[str, Any]:
        return {k: sorted(v) if isinstance(v, list) else v for k, v in filters.items()}

    return same(got.filters) == same(want)
