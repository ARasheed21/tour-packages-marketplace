"""The audit entry contract (A§6)."""

import enum
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.contracts.audit import ADMIN_NOTE_ACTIONS, REDACTED, AuditEntry, diff

ACTOR = uuid4()


def _entry(**overrides: Any) -> AuditEntry:
    values: dict[str, Any] = {
        "action": "tour.approved",
        "entity_type": "tour",
        "entity_id": uuid4(),
        "actor_id": ACTOR,
    }
    return AuditEntry(**values | overrides)


@pytest.mark.parametrize("action", ["a.b", "user.logged_in", "x" * 40 + "." + "y" * 39])
def test_valid_actions(action: str) -> None:
    assert _entry(action=action).action == action


@pytest.mark.parametrize(
    "action",
    ["", "approved", "Tour.approved", "tour.approved.now", "tour.", "tour.v2", "tour.a\n"]
    + ["x" * 40 + "." + "y" * 40],
)
def test_invalid_actions(action: str) -> None:
    with pytest.raises(ValidationError):
        _entry(action=action)


def test_nobody_means_the_system() -> None:
    assert _entry().actor_type == "user"
    assert _entry(actor_id=None).actor_type == "system"
    assert _entry(actor_id=None, actor_type="system").actor_type == "system"


@pytest.mark.parametrize(
    ("actor_id", "actor_type"),
    [(None, "user"), (None, "service"), (ACTOR, "system"), (ACTOR, "robot")],
)
def test_an_actor_must_match_its_type(actor_id: UUID | None, actor_type: str) -> None:
    with pytest.raises(ValidationError):
        _entry(actor_id=actor_id, actor_type=actor_type)


def test_a_reason_is_a_code() -> None:
    assert _entry(reason="no_answer").reason == "no_answer"
    for text in ("", "No licence", "code1", "x" * 41, "no_answer\n"):
        with pytest.raises(ValidationError):
            _entry(reason=text)


@pytest.mark.parametrize("action", sorted(ADMIN_NOTE_ACTIONS))
def test_a_note_on_an_admin_decision(action: str) -> None:
    assert _entry(action=action, note="Fake bookings, 3 reports").note


def test_a_note_is_refused_elsewhere_and_when_too_long() -> None:
    for action in ("booking.cancelled", "tour.approved", "provider.profile_updated"):
        with pytest.raises(ValidationError, match="note"):
            _entry(action=action, note="call me on 0100")
    # As long as the longest reason the API accepts, so that a valid suspension never fails.
    assert _entry(action="user.suspended", note="x" * 1000)
    with pytest.raises(ValidationError):
        _entry(action="user.suspended", note="x" * 1001)


def test_metadata_is_flat() -> None:
    flat = {"travelers": 3, "audience": "all", "ids": ["a", "b"], "x": None, "y": True, "z": 1.5}
    assert _entry(metadata=flat).metadata == flat
    for nested in ({"a": {"b": 1}}, {"a": [["b"]]}, {"a": [{"b": 1}]}):
        with pytest.raises(ValidationError):
            _entry(metadata=nested)


def test_a_change_is_a_pair_of_scalars() -> None:
    assert _entry(changes={"featured": [False, True]}).changes == {"featured": [False, True]}
    for bad in ([1], [1, 2, 3], [{"a": 1}, None], "ab"):
        with pytest.raises(ValidationError):
            _entry(changes={"field": bad})


def test_entries_are_frozen_and_closed() -> None:
    entry = _entry()
    with pytest.raises(ValidationError):
        entry.action = "tour.hidden"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        _entry(ip_address="127.0.0.1")


class Color(enum.Enum):
    red = "r"
    blue = "b"


def test_diff_keeps_only_what_changed() -> None:
    assert diff({"a": 1, "b": 2, "c": 3}, {"a": 1, "b": 5}) == {"b": [2, 5]}
    assert diff({"a": 1}, {"a": 1}) == {}
    assert diff({}, {"a": 1}) == {"a": [None, 1]}


def test_diff_gives_json_values() -> None:
    old_id, new_id = uuid4(), uuid4()
    moment = datetime(2026, 12, 19, 10, tzinfo=UTC)
    assert diff(
        {"color": Color.red, "day": date(2026, 1, 2), "at": None, "price": Decimal("1.50")},
        {"color": Color.blue, "day": date(2026, 1, 3), "at": moment, "price": Decimal("2.00")},
    ) == {
        "color": ["r", "b"],
        "day": ["2026-01-02", "2026-01-03"],
        "at": [None, "2026-12-19T10:00:00+00:00"],
        "price": ["1.50", "2.00"],
    }
    assert diff({"id": old_id}, {"id": new_id}) == {"id": [str(old_id), str(new_id)]}


def test_diff_hides_redacted_values() -> None:
    changed = diff(
        {"phone": "0100", "email": "a@b.c"}, {"phone": None, "email": "a@b.c"}, redact={"phone"}
    )
    assert changed == {"phone": [REDACTED, REDACTED]}
