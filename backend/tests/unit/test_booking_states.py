from datetime import UTC, datetime

import pytest

from app.core.errors import ConflictError
from app.modules.bookings.models import BookingStatus as S
from app.modules.bookings.states import BookingAction as A
from app.modules.bookings.states import (
    auto_complete_at,
    cancellation_deadline,
    counts_as_booking,
    holds_places,
    next_status,
    releases_places,
)

ALLOWED = {
    (S.pending, A.accept): S.accepted,
    (S.pending, A.reject): S.rejected,
    (S.pending, A.cancel): S.cancelled,
    (S.accepted, A.cancel): S.cancelled,
    (S.accepted, A.complete): S.completed,
    (S.pending, A.expire): S.expired,
    (S.accepted, A.auto_complete): S.completed,
    (S.accepted, A.no_show): S.no_show,
    (S.no_show, A.correct_to_completed): S.completed,
    (S.completed, A.correct_to_no_show): S.no_show,
}


@pytest.mark.parametrize("status", list(S))
@pytest.mark.parametrize("action", list(A))
def test_every_transition(status: S, action: A) -> None:
    if (status, action) in ALLOWED:
        assert next_status(status, action) is ALLOWED[status, action]
        return
    with pytest.raises(ConflictError) as exc:
        next_status(status, action)
    assert exc.value.code == "INVALID_STATE_TRANSITION"
    assert exc.value.details == {"from": status.value, "action": action.value}


def test_which_statuses_hold_places() -> None:
    assert {s for s in S if holds_places(s)} == {S.pending, S.accepted, S.completed, S.no_show}


def test_which_statuses_count_as_bookings() -> None:
    assert {s for s in S if counts_as_booking(s)} == {S.accepted, S.completed, S.no_show}


@pytest.mark.parametrize(("previous", "action"), sorted(ALLOWED, key=str))
def test_places_go_back_only_when_a_request_closes(previous: S, action: A) -> None:
    target = ALLOWED[previous, action]
    assert releases_places(previous, target) is (target in {S.rejected, S.cancelled, S.expired})


def test_deadline_counts_back_from_the_start() -> None:
    starts = datetime(2027, 3, 1, 7, tzinfo=UTC)  # 09:00 in Cairo
    assert cancellation_deadline(starts, 24) == datetime(2027, 2, 28, 7, tzinfo=UTC)


def test_auto_complete_counts_days_from_the_end() -> None:
    ends = datetime(2027, 3, 1, 22, tzinfo=UTC)  # midnight in Cairo after the last day
    assert auto_complete_at(ends, 3) == datetime(2027, 3, 4, 22, tzinfo=UTC)
