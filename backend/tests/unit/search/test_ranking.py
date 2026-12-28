import pytest

from app.search.ranking import merged
from app.search.types import Hit


def hits(ids: str, **preferred: int) -> list[Hit]:
    return [Hit(i, 1 / n, preferred.get(i, 0)) for n, i in enumerate(ids, 1)]


def test_high_in_both_lists_beats_first_in_one() -> None:
    assert merged([hits("abc"), hits("bd")])[0] == "b"


def test_what_is_in_one_list_only_stays() -> None:
    assert set(merged([hits("ab"), hits("cd")])) == set("abcd")


def test_confirmed_wishes_go_first_whatever_the_rank() -> None:
    words = hits("abcd", c=1, d=2)
    assert merged([words, hits("ab")]) == ["d", "c", "a", "b"]


@pytest.mark.parametrize("lists", [[], [[]], [[], []]])
def test_nothing_gives_nothing(lists: list[list[Hit]]) -> None:
    assert merged(lists) == []


def test_equal_ones_are_ordered_by_their_id() -> None:
    assert merged([hits("ba"), hits("ab")]) == ["a", "b"]
    assert merged([hits("ab"), hits("ba")]) == ["a", "b"]


def test_one_list_keeps_its_order() -> None:
    assert merged([hits("dbca")]) == list("dbca")
