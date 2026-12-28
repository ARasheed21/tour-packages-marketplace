"""Finds a project's own names, such as its places, however they are written."""

import re
from collections.abc import Iterable

from app.search.reading import folded

# Letters from which a name may differ in one, and in two. A shorter one is too easily another
# word: "parks" is not Paris.
_ONE_OFF = 7
_TWO_OFF = 8


def _plain(name: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", folded(name).replace("&", " and ")))


class Names:
    """For one search: it remembers what it was asked."""

    def __init__(self, items: Iterable[tuple[str, str]]) -> None:
        """Of (name, key). A name that two items share is found by none: choosing one of them
        would hide what belongs to the other."""
        self._keys: dict[str, str | None] = {}
        self._found: dict[str, str | None] = {}
        for name, key in items:
            plain = _plain(name)
            self._keys[plain] = key if self._keys.get(plain, key) == key else None

    def find(self, text: str) -> str | None:
        if text not in self._found:  # a sentence can repeat a word many times
            self._found[text] = self._find(text)
        return self._found[text]

    def _find(self, text: str) -> str | None:
        asked = _plain(text)
        if asked in self._keys or not asked:
            return self._keys.get(asked)
        may_differ = (len(asked) >= _ONE_OFF) + (len(asked) >= _TWO_OFF)
        near: dict[int, list[str]] = {}
        for name in self._keys:
            # A mistake in the first letter is rare, and leaving those out keeps this quick.
            if name[:1] == asked[0] and abs(len(name) - len(asked)) <= may_differ:
                near.setdefault(_differences(asked, name), []).append(name)
        closest = min(near, default=may_differ + 1)
        if closest > may_differ or len(near[closest]) > 1:
            return None
        return self._keys[near[closest][0]]


def _differences(a: str, b: str) -> int:
    """How many letters are missing, too many, wrong or swapped with the next one."""
    before: list[int] = []
    row = list(range(len(b) + 1))
    for i, letter in enumerate(a, 1):
        older, before, row = before, row, [i]
        for j, other in enumerate(b, 1):
            best = min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (letter != other))
            if i > 1 and j > 1 and letter == b[j - 2] and a[i - 2] == other:
                best = min(best, older[j - 2] + 1)
            row.append(best)
    return row[-1]
