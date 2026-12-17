"""What a delivery becomes after one attempt (spec D§9.2)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.email import Outcome, ProviderHealth, ProviderTry
from app.modules.notifications.delivery import MAX_ATTEMPTS, next_state
from app.modules.notifications.models import DeliveryStatus as S

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
MIDNIGHT = datetime(2026, 12, 18, tzinfo=UTC)


def _tries(*outcomes: Outcome) -> list[ProviderTry]:
    return [ProviderTry(f"p{i}", o, None, NOW, NOW) for i, o in enumerate(outcomes)]


def _state(attempts: int, *outcomes: Outcome) -> tuple[S, datetime | None, int]:
    return next_state(attempts, _tries(*outcomes), NOW, ProviderHealth(lambda: NOW), lambda: 0.5)


def test_sent() -> None:
    assert _state(1, Outcome.quota, Outcome.sent) == (S.sent, None, 1)


def test_permanent_is_dead_at_once() -> None:
    assert _state(1, Outcome.permanent) == (S.dead, None, 1)


@pytest.mark.parametrize(("attempt", "minutes"), [(1, 1), (2, 4), (3, 16), (4, 64), (5, 256)])
def test_transient_backs_off(attempt: int, minutes: int) -> None:
    status, when, attempts = _state(attempt, Outcome.transient)
    assert (status, attempts) == (S.failed, attempt)
    assert when == NOW + timedelta(minutes=minutes)  # rng 0.5: no jitter


def test_the_last_attempt_is_dead() -> None:
    assert _state(MAX_ATTEMPTS, Outcome.quota, Outcome.transient) == (S.dead, None, MAX_ATTEMPTS)


def test_every_provider_full_waits_for_midnight_and_gives_the_attempt_back() -> None:
    assert _state(MAX_ATTEMPTS, Outcome.quota, Outcome.quota) == (
        S.pending,
        MIDNIGHT + timedelta(minutes=5),
        MAX_ATTEMPTS - 1,
    )


def test_no_provider_available_waits_for_the_first_to_come_back() -> None:
    health = ProviderHealth(lambda: NOW)
    health.record("gmail_script", Outcome.quota)
    assert next_state(3, [], NOW, health, lambda: 0.5) == (S.pending, MIDNIGHT, 2)
