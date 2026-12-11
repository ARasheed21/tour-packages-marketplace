import pytest

from app.core.errors import ConflictError
from app.modules.tours.models import TourStatus
from app.modules.tours.states import TourAction, next_status

# Every allowed move. Anything not listed must be refused.
ALLOWED = {
    ("draft", "submit"): "pending_review",
    ("rejected", "submit"): "pending_review",
    ("unpublished", "submit"): "pending_review",
    ("pending_review", "approve"): "published",
    ("pending_review", "reject"): "rejected",
    ("published", "unpublish"): "unpublished",
    ("published", "hide"): "hidden",
    ("unpublished", "hide"): "hidden",
    ("hidden", "restore"): "unpublished",
    ("draft", "archive"): "archived",
    ("pending_review", "archive"): "archived",
    ("published", "archive"): "archived",
    ("rejected", "archive"): "archived",
    ("unpublished", "archive"): "archived",
    ("hidden", "archive"): "archived",
}


@pytest.mark.parametrize("status", list(TourStatus))
@pytest.mark.parametrize("action", list(TourAction))
def test_transition_matrix(status: TourStatus, action: TourAction) -> None:
    expected = ALLOWED.get((status.value, action.value))
    if expected is not None:
        assert next_status(status, action) == expected
        return
    with pytest.raises(ConflictError) as exc:
        next_status(status, action)
    assert exc.value.code == "INVALID_STATE_TRANSITION"
    assert exc.value.details == {"from": status.value, "action": action.value}
