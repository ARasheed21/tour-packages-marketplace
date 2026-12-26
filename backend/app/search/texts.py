"""An item's text in parts that a model reads well."""

from app.search.types import Document

SIZE = 1_500  # characters
OVERLAP = 150


def pieces(text: str, size: int = SIZE, overlap: int = OVERLAP) -> list[str]:
    """Cut between words. What stands at a border is in both pieces, so that it is found. Always
    at least one piece: an item without a text still has its title."""
    text = text.strip()
    found, start = [], 0
    while len(text) - start > size:
        cut = _last_blank(text, start + overlap + 1, start + size + 1)
        if cut is None:  # one word is longer than a piece
            cut = start + size
        if piece := text[start:cut].strip():
            found.append(piece)
        again = _last_blank(text, max(start, cut - overlap - 1), cut - overlap)
        if again is None:
            again = _first_blank(text, cut - overlap, cut)
        start = cut if again is None else again + 1
    if (piece := text[start:].strip()) or not found:
        found.append(piece)
    return found


def _last_blank(text: str, start: int, end: int) -> int | None:
    return next((i for i in range(end - 1, start - 1, -1) if text[i].isspace()), None)


def _first_blank(text: str, start: int, end: int) -> int | None:
    return next((i for i in range(start, end) if text[i].isspace()), None)


def parts(document: Document) -> list[str]:
    """What the model reads: every part starts with what the item is."""
    return [
        "\n".join(line for line in (document.title, document.keywords, piece) if line)
        for piece in pieces(document.text)
    ]
