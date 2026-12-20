"""Tour start and end instants (booking design B§13, Review focus 2)."""
# ruff: noqa: E501

from datetime import UTC, date, datetime, time

import pytest

from app.core.errors import UnprocessableError
from app.modules.tours.times import (
    local_label,
    tour_times,
    validate_zone,
    zone_label,
)


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


@pytest.mark.parametrize(
    ("day", "start", "zone", "days", "starts", "ends"),
    [
        # Cairo: UTC+2 in winter, UTC+3 in summer.
        (date(2027, 1, 3), time(9), "Africa/Cairo", 1, utc(2027, 1, 3, 7), utc(2027, 1, 3, 22)),
        (date(2027, 7, 3), time(9), "Africa/Cairo", 1, utc(2027, 7, 3, 6), utc(2027, 7, 3, 21)),
        # New York: winter, summer, and a 3-day tour over the spring change.
        (date(2027, 1, 4), time(9), "America/New_York", 1, utc(2027, 1, 4, 14), utc(2027, 1, 5, 5)),
        (date(2027, 7, 4), time(9), "America/New_York", 1, utc(2027, 7, 4, 13), utc(2027, 7, 5, 4)),
        (date(2027, 3, 13), time(9), "America/New_York", 3, utc(2027, 3, 13, 14), utc(2027, 3, 16, 4)),
        # The far ends of the map.
        (date(2027, 1, 1), time(9), "Pacific/Kiritimati", 1, utc(2026, 12, 31, 19), utc(2027, 1, 1, 10)),
        (date(2027, 1, 1), time(9), "Pacific/Pago_Pago", 1, utc(2027, 1, 1, 20), utc(2027, 1, 2, 11)),
        # Two weeks, and a tour without a duration yet (counts as one day).
        (date(2027, 1, 1), time(0), "UTC", 14, utc(2027, 1, 1), utc(2027, 1, 15)),
        (date(2027, 1, 1), time(23, 30), "UTC", None, utc(2027, 1, 1, 23, 30), utc(2027, 1, 2)),
    ],
)  # fmt: skip
def test_times(
    day: date, start: time, zone: str, days: int | None, starts: datetime, ends: datetime
) -> None:
    assert tour_times(day, start, zone, days) == (starts, ends)


def test_a_time_the_clocks_skip_is_refused() -> None:
    with pytest.raises(UnprocessableError) as caught:  # 02:00 -> 03:00 on 14 March 2027
        tour_times(date(2027, 3, 14), time(2, 30), "America/New_York", 1)
    assert caught.value.code == "TIME_NOT_IN_ZONE"
    assert caught.value.details == {"date": "2027-03-14", "start_time": "02:30"}


def test_a_time_that_happens_twice_is_the_first() -> None:
    # 01:30 happens twice on 7 November 2027: first in summer time (UTC-4).
    starts, _ = tour_times(date(2027, 11, 7), time(1, 30), "America/New_York", 1)
    assert starts == utc(2027, 11, 7, 5, 30)


@pytest.mark.parametrize("name", ["Africa/Cairo", "UTC", "America/Argentina/Buenos_Aires"])
def test_known_zones(name: str) -> None:
    assert validate_zone(name) == name


@pytest.mark.parametrize("name", ["Cairo", "africa/cairo", "", "../etc/passwd", "UTC+2"])
def test_unknown_zones(name: str) -> None:
    with pytest.raises(UnprocessableError) as caught:
        validate_zone(name)
    assert caught.value.code == "INVALID_TIME_ZONE"


def test_labels() -> None:
    assert zone_label("America/Argentina/Buenos_Aires") == "Buenos Aires"
    assert zone_label("UTC") == "UTC"
    assert local_label(utc(2027, 1, 3, 7), "Africa/Cairo") == "Sun 3 Jan 2027, 09:00 (Cairo time)"
