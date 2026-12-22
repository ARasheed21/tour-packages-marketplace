"""Which penalty applies when, and how much it is (cancellation design, "Data model")."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.modules.cancellation.terms import (
    FALLBACK_TERMS,
    CancellationTerms,
    applies_until,
    free_until,
    penalty_amount,
    percent_at,
)

START = datetime(2027, 2, 20, 7, tzinfo=UTC)
SECOND = timedelta(seconds=1)


def terms(*rules: tuple[int, int]) -> CancellationTerms:
    return CancellationTerms.model_validate(
        {
            "policy_id": None,
            "name": "Test",
            "description": "Test",
            "rules": [{"min_hours_before": h, "penalty_percent": p} for h, p in rules],
        }
    )


MODERATE = terms((168, 0), (24, 50), (0, 100))


@pytest.mark.parametrize(
    ("before", "percent"),
    [
        (timedelta(days=60), 0),
        (timedelta(days=7), 0),
        (timedelta(days=7) - SECOND, 50),
        (timedelta(hours=24), 50),
        (timedelta(hours=24) - SECOND, 100),
        (SECOND, 100),
        (timedelta(0), 100),
        (-SECOND, 100),
    ],
)
def test_the_penalty_on_both_sides_of_each_limit(before: timedelta, percent: int) -> None:
    assert percent_at(MODERATE, START, START - before) == percent


def test_until_when_the_present_penalty_applies() -> None:
    week, day = START - timedelta(days=7), START - timedelta(days=1)
    assert applies_until(MODERATE, START, week) == week
    assert applies_until(MODERATE, START, week + SECOND) == day
    assert applies_until(MODERATE, START, day + SECOND) is None
    assert free_until(MODERATE, START) == week


def test_rules_with_the_same_penalty_read_as_one() -> None:
    same = terms((72, 0), (48, 0), (24, 100), (0, 100))
    assert applies_until(same, START, START - timedelta(days=30)) == START - timedelta(hours=48)
    assert free_until(same, START) == START - timedelta(hours=48)
    assert applies_until(same, START, START - timedelta(hours=30)) is None


def test_a_policy_that_is_always_or_never_free() -> None:
    always, never = terms((0, 0)), terms((24, 50), (0, 100))
    assert percent_at(always, START, START - SECOND) == 0
    assert applies_until(always, START, START - timedelta(days=3)) is None
    assert free_until(always, START) == START
    assert free_until(never, START) is None
    assert percent_at(never, START, START - timedelta(days=99)) == 50


def test_hours_are_elapsed_hours_when_clocks_change() -> None:
    # Cairo goes forward in the night to 30 April 2027: 09:00 is 07:00 UTC before, 06:00 after.
    start = datetime(2027, 4, 30, 6, tzinfo=UTC)
    limit = datetime(2027, 4, 29, 6, tzinfo=UTC)  # 08:00 in Cairo, not 09:00
    assert free_until(FALLBACK_TERMS, start) == limit
    assert percent_at(FALLBACK_TERMS, start, limit) == 0
    assert percent_at(FALLBACK_TERMS, start, limit + SECOND) == 100


@pytest.mark.parametrize(
    ("total", "percent", "amount"),
    [
        ("400.00", 50, "200.00"),
        ("33.33", 50, "16.67"),
        ("0.01", 50, "0.01"),
        ("0.01", 49, "0.00"),
        ("100.00", 0, "0.00"),
        ("99999999999.99", 100, "99999999999.99"),
    ],
)
def test_the_amount_is_rounded_to_the_cent(total: str, percent: int, amount: str) -> None:
    assert str(penalty_amount(Decimal(total), percent)) == amount


def test_rules_are_kept_with_the_most_hours_first() -> None:
    assert [r.min_hours_before for r in terms((0, 100), (168, 0), (24, 50)).rules] == [168, 24, 0]


@pytest.mark.parametrize(
    "rules",
    [
        [],
        [(5, 0), (4, 0), (3, 0), (2, 0), (1, 0), (0, 0)],  # six
        [(24, 0)],  # says nothing about the last day
        [(24, 0), (24, 50), (0, 100)],
        [(24, 50), (0, 0)],  # cheaper at the last moment
        [(2161, 0), (0, 100)],
        [(24, 0), (0, 101)],
        [(24, -1), (0, 100)],
    ],
)
def test_rules_that_make_no_sense_are_refused(rules: list[tuple[int, int]]) -> None:
    with pytest.raises(ValidationError):
        terms(*rules)
