from datetime import UTC, date, datetime

import pytest

from app.core.errors import ConflictError
from app.modules.bookings.models import BookingStatus as S
from app.modules.bookings.states import BookingAction as A
from app.modules.bookings.states import cancellation_deadline, next_status

ALLOWED = {
    (S.pending, A.accept): S.accepted,
    (S.pending, A.reject): S.rejected,
    (S.pending, A.cancel): S.cancelled,
    (S.accepted, A.cancel): S.cancelled,
    (S.accepted, A.complete): S.completed,
    (S.pending, A.expire): S.rejected,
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


def test_deadline_counts_back_from_the_start_of_the_date() -> None:
    assert cancellation_deadline(date(2027, 3, 1), 24) == datetime(2027, 2, 28, tzinfo=UTC)
