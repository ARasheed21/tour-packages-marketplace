"""The marketplace's own words for a sentence's numbers (`app/search_config.py`)."""

from datetime import date
from typing import Any

import pytest

from app.search.reading import checked, read_by_rules
from app.search_config import FILTERS, IGNORED_WORDS

TODAY = date(2027, 1, 10)


async def nowhere(name: str, text: str) -> str | None:
    return None


@pytest.mark.parametrize(
    "sentence, want",
    [
        ("رحلة لشخصين بأقل من ٥٠ دولار", {"group_size": 2, "max_price": 50}),
        ("رحلة لفردين", {"group_size": 2}),
        ("٥٠ دولار للشخصين", {"group_size": 2, "max_price": 50}),
        ("رحلة يومين لشخصين", {"group_size": 2, "max_days": 2}),
        ("رحلة لشخصين أو ٣ أشخاص", {"group_size": 3}),
        ("أقل من شخصين", {}),
        ("رحلة لخمسة أشخاص", {"group_size": 5}),
        ("تجربة شخصية", {}),  # "a personal experience"
    ],
)
async def test_two_people_in_one_arabic_word(sentence: str, want: dict[str, Any]) -> None:
    ruled = await read_by_rules(sentence, FILTERS, nowhere, TODAY, IGNORED_WORDS)
    assert ruled.filters == want
    # The model leaves the number out, as it did on the live site.
    assert (await checked({}, sentence, FILTERS, nowhere, TODAY)).filters == want


@pytest.mark.parametrize(
    "sentence, want",
    [
        ("لشخصين أو أكثر", {"group_size": 2}),
        ("يومين أو أقل", {"max_days": 2}),
        ("يومين على الأقل", {"min_days": 2}),
        ("a week or more", {"min_days": 7}),
        ("a week max", {"max_days": 7}),
    ],
)
async def test_a_limit_may_follow_a_word_that_is_the_number(
    sentence: str, want: dict[str, Any]
) -> None:
    got = await read_by_rules(sentence, FILTERS, nowhere, TODAY, IGNORED_WORDS)
    assert (got.filters, got.words) == (want, "")


async def test_nothing_of_the_word_is_left_to_look_for() -> None:
    got = await read_by_rules("رحلة لشخصين", FILTERS, nowhere, TODAY, IGNORED_WORDS)
    assert got.words == ""
