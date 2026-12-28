"""One ranking out of several lists."""

from collections.abc import Sequence

from app.search.types import Hit


def merged(lists: Sequence[Sequence[Hit]], k: int = 60) -> list[str]:
    """First what is known to have the most wishes. Among those, reciprocal rank fusion: places
    count and scores don't, because those of two lists can't be compared."""
    points: dict[str, float] = {}
    preferred: dict[str, int] = {}
    for hits in lists:
        for rank, hit in enumerate(hits, 1):
            points[hit.doc_id] = points.get(hit.doc_id, 0.0) + 1 / (k + rank)
            preferred[hit.doc_id] = hit.preferred
    return sorted(points, key=lambda i: (-preferred[i], -points[i], i))
