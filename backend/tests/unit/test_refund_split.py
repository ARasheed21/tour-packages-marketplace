"""What goes back, and what is kept: the parts always add up."""

import random

import pytest

from app.modules.payments.split import Split, split


@pytest.mark.parametrize(
    ("penalty", "expected"),
    [  # the table of the design: $400 at EGP 50, 10% commission
        (0, Split(kept=0, refund=2_000_000, commission=0, payee=0)),
        (20_000, Split(kept=1_000_000, refund=1_000_000, commission=100_000, payee=900_000)),
        (40_000, Split(kept=2_000_000, refund=0, commission=200_000, payee=1_800_000)),
        (99_999, Split(kept=2_000_000, refund=0, commission=200_000, payee=1_800_000)),
    ],
)
def test_the_examples_of_the_design(penalty: int, expected: Split) -> None:
    assert split(2_000_000, 40_000, penalty, 10) == expected


def test_half_a_piastre_goes_up() -> None:
    assert split(5, 10_000, 5_000, 50) == Split(kept=3, refund=2, commission=2, payee=1)


def test_the_parts_always_add_up() -> None:
    chance = random.Random(2)
    for _ in range(5_000):
        paid, price = chance.randint(1, 10**9), chance.randint(1, 10**7)
        parts = split(paid, price, chance.randint(0, 2 * price), chance.randint(0, 100))
        assert parts.kept + parts.refund == paid
        assert parts.commission + parts.payee == parts.kept
        assert min(parts.kept, parts.refund, parts.commission, parts.payee) >= 0
