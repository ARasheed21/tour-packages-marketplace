"""Tour lifecycle rules (design doc §8). Every status change goes through this table."""

from enum import StrEnum

from app.core.errors import ConflictError
from app.modules.tours.models import TourStatus

S = TourStatus

EDITABLE = frozenset({S.draft, S.rejected, S.unpublished})
# What can also change while the tour is live, without a new approval: the policy, which an admin
# has checked already, the price, and the answers about its features.
LIVE_CHANGES = EDITABLE | {S.published}
DATES_LOCKED = frozenset({S.hidden, S.archived})


class TourAction(StrEnum):
    submit = "submit"
    approve = "approve"
    reject = "reject"
    unpublish = "unpublish"
    hide = "hide"
    restore = "restore"
    archive = "archive"


_TRANSITIONS: dict[TourAction, tuple[frozenset[TourStatus], TourStatus]] = {
    TourAction.submit: (EDITABLE, S.pending_review),
    TourAction.approve: (frozenset({S.pending_review}), S.published),
    TourAction.reject: (frozenset({S.pending_review}), S.rejected),
    TourAction.unpublish: (frozenset({S.published}), S.unpublished),
    TourAction.hide: (frozenset({S.published, S.unpublished}), S.hidden),
    TourAction.restore: (frozenset({S.hidden}), S.unpublished),
    TourAction.archive: (frozenset(S) - {S.archived}, S.archived),
}


def next_status(current: TourStatus, action: TourAction) -> TourStatus:
    allowed_from, target = _TRANSITIONS[action]
    if current not in allowed_from:
        raise ConflictError(
            "INVALID_STATE_TRANSITION",
            f"Cannot {action.value} a tour that is {current.value}.",
            {"from": current.value, "action": action.value},
        )
    return target
