"""The two measures, and whether the test searches themselves make sense."""

import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.search.quality import found_in_first, reading_is_right
from app.search.reading import checked, read_by_rules
from app.search.types import Reading
from app.search_config import DIMENSIONS, EMBEDDERS, EXAMPLES, FILTERS, READER
from app.tour_features import FEATURE_KEYS
from scripts.search_quality import Names, cosine, fits, ranked, unpacked

DATA = Path(__file__).parents[2] / "search_quality"
TOURS: list[dict[str, Any]] = json.loads((DATA / "tours.json").read_text("utf-8"))
_FILE = json.loads((DATA / "searches.json").read_text("utf-8"))
SEARCHES: list[dict[str, Any]] = _FILE["searches"]
TODAY = date.fromisoformat(_FILE["today"])
ANSWERS: dict[str, Any] = json.loads((DATA / "answers.json").read_text("utf-8"))
BY_KEY = {t["key"]: t for t in TOURS}


def test_a_right_one_among_the_first() -> None:
    assert found_in_first(["a", "b", "c"], {"c"}, 3)
    assert not found_in_first(["a", "b", "c"], {"c"}, 2)
    assert not found_in_first([], {"c"})
    assert not found_in_first(["a"], [])


def test_a_reading_is_right_only_as_a_whole() -> None:
    want = {"max_price": 200, "features": ["b", "a"]}
    assert reading_is_right(Reading({"max_price": 200.0, "features": ["a", "b"]}, "x"), want)
    assert not reading_is_right(Reading({"max_price": 200}, "x"), want)
    assert not reading_is_right(Reading({**want, "max_days": 1}, "x"), want)
    assert reading_is_right(Reading({}, "x"), {})


def test_there_are_enough_searches_of_each_kind() -> None:
    kinds = Counter(s["kind"] for s in SEARCHES)
    assert (len(TOURS), len(SEARCHES)) == (60, 50)
    assert len(BY_KEY) == 60
    assert len({t["destination"] for t in TOURS}) >= 8
    assert kinds["arabic"] == 10
    assert kinds["typing_mistakes"] >= 5
    assert sum(not s["right"] for s in SEARCHES) == 5
    assert all(set(t["features"]) <= FEATURE_KEYS for t in TOURS)
    assert all(len(s["sentence"]) <= 200 for s in SEARCHES)


def test_no_test_search_is_an_example_for_the_model() -> None:
    assert not {e[0] for e in EXAMPLES} & {s["sentence"] for s in SEARCHES}


@pytest.mark.parametrize("search", SEARCHES, ids=lambda s: s["sentence"][:40])
async def test_the_right_answers_agree_with_each_other(search: dict[str, Any]) -> None:
    wrong = [key for key in search["right"] if not fits(BY_KEY[key], search["filters"])]
    assert not wrong
    # The expected filters survive the check, so a perfect model can be perfect.
    raw = search["filters"]
    got = await checked(raw, search["sentence"], FILTERS, Names(TOURS).resolve, TODAY)
    assert reading_is_right(got, search["filters"]), got


async def test_the_rules_never_invent_a_number() -> None:
    names = Names(TOURS)
    for search in SEARCHES:
        got = await read_by_rules(search["sentence"], FILTERS, names.resolve, TODAY)
        for name in ("max_price", "min_price", "max_days", "min_days", "group_size", "min_rating"):
            assert got.filters.get(name) == search["filters"].get(name), (search["sentence"], got)


async def test_the_chosen_models_do_what_they_were_chosen_for() -> None:
    """Their real answers, saved by scripts/search_quality.py. Another model needs new ones."""
    said, numbers = ANSWERS["readers"][READER.name], ANSWERS["embedders"][EMBEDDERS[0].name]
    tours = {key: unpacked(v) for key, v in numbers["tours"].items()}
    assert set(tours) == set(BY_KEY)
    assert {len(v) for v in tours.values()} == {DIMENSIONS}
    names, read, first = Names(TOURS), [], []
    for search in SEARCHES:
        sentence = search["sentence"]
        got = await checked(said[sentence]["raw"], sentence, FILTERS, names.resolve, TODAY)
        read.append(reading_is_right(got, search["filters"]))
        if search["right"]:
            question = unpacked(numbers["searches"][sentence])
            near = {key: cosine(question, v) for key, v in tours.items()}
            first.append(found_in_first(ranked(TOURS, near, got.filters), search["right"], 1))
    assert sum(read) >= 0.9 * len(read)
    assert sum(first) >= 0.9 * len(first)
