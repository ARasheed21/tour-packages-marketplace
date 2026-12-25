"""The rules for tour prices: both sides of every number, and the example from the design."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from pricing_engine import NoSuggestion, Suggestion, recommend

from app.pricing_config import TOUR_PRICING, TourFacts

NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)
DAY = timedelta(days=1)
# A date that no rule has anything to say about.
CALM = TourFacts(
    price=Decimal(120),
    currency="USD",
    capacity=100,
    places_left=70,
    sold=30,
    bookings=10,
    starts_at=NOW + 40 * DAY,
    changed_at=None,
    reference_price=Decimal(120),
    lowest_price=None,
    similar_price=None,
    similar_providers=0,
)


def ask(**facts: Any) -> Suggestion | NoSuggestion:
    values = dict(facts)
    if "days" in values:
        values["starts_at"] = NOW + values.pop("days") * DAY
    if "sold" in values:
        values.setdefault("places_left", CALM.capacity - values["sold"])
    if "price" in values:
        values.setdefault("reference_price", values["price"])
    return recommend(replace(CALM, **values), TOUR_PRICING, NOW)


def codes(**facts: Any) -> list[str] | str:
    """The reasons of the suggestion, or why there is none."""
    answer = ask(**facts)
    return [r.code for r in answer.reasons] if isinstance(answer, Suggestion) else answer.reason


def test_the_example_from_the_design() -> None:
    answer = ask(
        price=Decimal(120),
        capacity=20,
        sold=15,
        places_left=5,
        bookings=6,
        days=21,
        similar_price=Decimal("150.00"),
        similar_providers=7,
    )
    assert isinstance(answer, Suggestion)
    assert (answer.price, answer.evidence) == (Decimal(135), "good")
    assert [r.message for r in answer.reasons] == [
        "15 of 20 places are sold with 21 days left.",
        "Similar tours cost about $150.",
    ]
    assert answer.expires_at == NOW + timedelta(hours=48)


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        # Filling fast: 70% sold, 14 days, 2 bookings.
        ({"sold": 70, "days": 14}, ["filling_fast"]),
        ({"sold": 69, "days": 14}, "no_rule"),
        ({"sold": 70, "days": 13}, "no_rule"),
        ({"sold": 70, "days": 13.99}, "no_rule"),
        ({"sold": 70, "days": 14, "bookings": 2}, ["filling_fast"]),
        ({"sold": 70, "days": 14, "bookings": 1}, "no_rule"),
        # Filling early: 50% sold, 30 days, 2 bookings.
        ({"sold": 50, "days": 30}, ["filling_early"]),
        ({"sold": 49, "days": 30}, "no_rule"),
        ({"sold": 50, "days": 29}, "no_rule"),
        ({"sold": 50, "days": 30, "bookings": 2}, ["filling_early"]),
        ({"sold": 50, "days": 30, "bookings": 1}, "no_rule"),
        ({"sold": 70, "days": 30}, ["filling_fast"]),  # only the first rule about places counts
        # Many places left: under 20% sold, 3 to 14 days.
        ({"sold": 19, "days": 14}, ["many_left"]),
        ({"sold": 20, "days": 14}, "no_rule"),
        ({"sold": 0, "bookings": 0, "days": 14}, ["many_left"]),
        ({"sold": 19, "days": 14.99}, ["many_left"]),  # it says 14 days left
        ({"sold": 19, "days": 15}, "no_rule"),
        ({"sold": 19, "days": 3}, ["many_left"]),
        # Requests that wait for an answer hold places: then not many are left.
        ({"sold": 0, "bookings": 0, "places_left": 80, "days": 14}, "no_rule"),
        ({"sold": 0, "bookings": 0, "places_left": 81, "days": 14}, ["many_left"]),
    ],
)
def test_places(facts: dict[str, Any], expected: Any) -> None:
    assert codes(**facts) == expected


@pytest.mark.parametrize(
    ("price", "providers", "expected"),
    [
        ("85.00", 5, "no_rule"),  # exactly 15% under 100
        ("84.99", 5, ["below_similar"]),
        ("84.99", 4, "no_rule"),
        ("115.00", 5, "no_rule"),
        ("115.01", 5, ["above_similar"]),
        ("115.01", 4, "no_rule"),
    ],
)
def test_similar_tours(price: str, providers: int, expected: Any) -> None:
    facts = {"similar_price": Decimal("100.00"), "similar_providers": providers}
    assert codes(price=Decimal(price), **facts) == expected


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ({"places_left": 0}, "sold_out"),
        ({"places_left": -1}, "sold_out"),  # after the capacity went down
        ({"places_left": 1}, ["filling_fast"]),
        ({"days": 2 + 23 / 24}, "too_close"),
        ({"days": -1}, "too_close"),
        ({"changed_at": NOW - timedelta(days=6, hours=23)}, "changed_recently"),
        ({"changed_at": NOW - 7 * DAY}, ["filling_fast"]),
    ],
)
def test_what_stops_a_suggestion(facts: dict[str, Any], expected: Any) -> None:
    assert codes(**{"sold": 80, "days": 21} | facts) == expected


def test_too_close_ends_at_three_days() -> None:
    assert codes(sold=0, days=3) == ["many_left"]
    assert codes(sold=0, days=3 - 1 / 86400) == "too_close"


def test_at_most_15_percent_in_30_days() -> None:
    facts: dict[str, Any] = {"sold": 80, "days": 21, "price": Decimal(110)}
    answer = ask(**facts, reference_price=Decimal(100))
    assert isinstance(answer, Suggestion)
    assert (answer.price, answer.limited_by) == (115, ("max_change",))
    assert codes(**facts, reference_price=Decimal(95)) == "limit"
    # After a cut by hand, a further cut stops at 15% too.
    facts = {"sold": 0, "days": 10, "price": Decimal(90)}
    answer = ask(**facts, reference_price=Decimal(100))
    assert isinstance(answer, Suggestion) and answer.price == 85


def test_never_under_the_lowest_price() -> None:
    facts: dict[str, Any] = {"sold": 0, "days": 10, "price": Decimal(120)}
    answer = ask(**facts, lowest_price=Decimal(115))
    assert isinstance(answer, Suggestion)
    assert (answer.price, answer.limited_by) == (115, ("lowest_price",))
    assert codes(**facts, lowest_price=Decimal(120)) == "limit"


@pytest.mark.parametrize(
    ("price", "expected"), [("40", "44"), ("49", "55"), ("120", "130"), ("199", "220")]
)
def test_steps(price: str, expected: str) -> None:
    """To $1 below $50, to $5 below $200, to $10 above."""
    answer = ask(price=Decimal(price), sold=80, days=21)
    assert isinstance(answer, Suggestion) and answer.price == Decimal(expected)


def test_small_prices_of_similar_tours_show_their_cents() -> None:
    answer = ask(price=Decimal(7), similar_price=Decimal("9.45"), similar_providers=5, sold=80)
    assert isinstance(answer, Suggestion)
    assert answer.reasons[-1].message == "Similar tours cost about $9.45."


def test_every_code_has_a_sentence() -> None:
    answered = {"sold_out", "too_close", "changed_recently", "dismissed_recently"}
    rules = {"filling_fast", "filling_early", "many_left", "below_similar", "above_similar"}
    engine = {"no_rule", "cancelled_out", "limit", "too_small"}
    assert set(TOUR_PRICING.messages) == answered | rules | engine
