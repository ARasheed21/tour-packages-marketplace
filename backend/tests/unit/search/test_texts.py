import time

import pytest

from app.search.texts import parts, pieces
from app.search.types import Document

WORDS = " ".join(f"word{i}" for i in range(2_300))  # about 20,000 characters


def test_a_long_text_is_covered_without_cutting_words() -> None:
    found = pieces(WORDS, size=1_500, overlap=150)
    assert all(0 < len(p) <= 1_500 for p in found)
    assert {w for p in found for w in p.split()} == set(WORDS.split())
    for before, after in zip(found, found[1:], strict=False):
        shared = after[: after.index(" ")]
        assert shared in before.split()  # what stands at a border is whole in one of them
        assert before.split()[-1] in after.split()


@pytest.mark.parametrize("text", ["", "   ", "camp", "a" * 1_500])
def test_a_short_text_is_one_piece(text: str) -> None:
    assert pieces(text) == [text.strip()]


@pytest.mark.parametrize(
    "text", ["a" * 20_000, "a" * 1_501, f"camp {'b' * 5_000} fire", "ص" * 4_000]
)
def test_words_longer_than_a_piece_are_cut(text: str) -> None:
    found = pieces(text)
    assert all(0 < len(p) <= 1_500 for p in found)
    assert sum(map(len, found)) >= len(text.replace(" ", ""))


def test_many_blanks_make_no_empty_pieces() -> None:
    assert pieces("camp" + " " * 10_000 + "fire") == ["camp", "fire"]


def test_every_part_starts_with_the_title() -> None:
    found = parts(Document("1", "Night in the desert", "Siwa, Adventure", WORDS))
    assert len(found) > 10
    assert all(p.startswith("Night in the desert\nSiwa, Adventure\n") for p in found)


def test_a_very_long_text_takes_no_time() -> None:
    started = time.perf_counter()
    pieces("a " * 200_000)
    assert time.perf_counter() - started < 1
