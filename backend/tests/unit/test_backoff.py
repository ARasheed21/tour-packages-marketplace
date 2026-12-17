"""The retry delay shared by the outbox relay and email deliveries (Global Constraints)."""

from datetime import timedelta

import pytest

from app.core.worker import backoff_delay

SIX_HOURS = 6 * 3600


@pytest.mark.parametrize(
    ("attempt", "base_seconds"),
    [(1, 60), (2, 240), (3, 960), (4, 3840), (5, 15360), (6, SIX_HOURS), (9, SIX_HOURS)],
)
def test_the_delay_grows_four_times_and_is_capped_at_six_hours(
    attempt: int, base_seconds: int
) -> None:
    assert backoff_delay(attempt, rng=lambda: 0.0) == timedelta(seconds=base_seconds * 0.8)
    assert backoff_delay(attempt, rng=lambda: 1.0) == timedelta(seconds=base_seconds * 1.2)


def test_the_first_retries_are_48_to_72_and_192_to_288_seconds() -> None:
    assert backoff_delay(1, rng=lambda: 0.0) == timedelta(seconds=48)
    assert backoff_delay(1, rng=lambda: 1.0) == timedelta(seconds=72)
    assert backoff_delay(2, rng=lambda: 0.0) == timedelta(seconds=192)
    assert backoff_delay(2, rng=lambda: 1.0) == timedelta(seconds=288)


def test_the_default_jitter_stays_within_twenty_percent() -> None:
    for _ in range(200):
        assert timedelta(seconds=48) <= backoff_delay(1) <= timedelta(seconds=72)
