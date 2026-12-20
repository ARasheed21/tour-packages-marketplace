"""Booking rules count from a tour's real start (B2), never from a UTC calendar day."""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
GUARDED = [
    *sorted((APP / "modules" / "bookings").glob("*.py")),
    APP / "integrations" / "notifications.py",
]
# A UTC "today", or a datetime cut down to its UTC day.
PATTERN = re.compile(r"\butc_today\b|\.date\(\)")


def test_no_booking_rule_uses_a_utc_day() -> None:
    found = [
        f"{path.relative_to(APP)}:{number}: {line.strip()}"
        for path in GUARDED
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if PATTERN.search(line) and not line.lstrip().startswith("#")
    ]
    assert not found, "Use TourDate.starts_at instead:\n" + "\n".join(found)


def test_the_guard_sees_them() -> None:
    for line in ("if date.date < utc_today():", "today = now.date()"):
        assert PATTERN.search(line), line
