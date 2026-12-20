"""When a tour date starts and ends (booking design B§4.2, B§6.1).

The truth is the local date, the local start time and the tour's IANA time zone. The instants
`starts_at` and `ends_at` (UTC) are derived here, and only here, so Python and the database
never disagree. Zone data comes from the `tzdata` package, so every machine has the same rules.
"""

import datetime as dt
import zoneinfo
from functools import cache
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo, available_timezones

from app.core.errors import ConflictError, UnprocessableError

if TYPE_CHECKING:
    from app.modules.tours.models import Tour, TourDate

# Only the tzdata package, never the system's files: Windows has none, and Railway's image and
# CI may carry other versions. The tour_times_refresh job follows this package's version.
zoneinfo.reset_tzpath(to=())

DEFAULT_START_TIME = dt.time(9, 0)


@cache
def _zones() -> frozenset[str]:
    return frozenset(available_timezones())


def is_zone(name: str) -> bool:
    return name in _zones()


def validate_zone(name: str) -> str:
    """The name if it is an IANA time zone this platform knows, else 422 INVALID_TIME_ZONE."""
    if not is_zone(name):
        raise UnprocessableError(
            "INVALID_TIME_ZONE",
            "This is not a time zone we know. Use an IANA name such as Africa/Cairo.",
            {"time_zone": name},
        )
    return name


def _local(date: dt.date, start: dt.time, zone: ZoneInfo) -> dt.datetime:
    # fold=0: a time that happens twice (clocks go back) is its first occurrence.
    return dt.datetime.combine(date, start.replace(tzinfo=None, fold=0), zone)


def tour_times(
    date: dt.date, start_time: dt.time, time_zone: str, duration_days: int | None
) -> tuple[dt.datetime, dt.datetime]:
    """(starts_at, ends_at) in UTC for a tour date.

    A start time that doesn't exist on that day (clocks go forward) is refused with 422
    TIME_NOT_IN_ZONE. The tour ends at local midnight after its last day; a tour without a
    duration yet counts as one day."""
    zone = ZoneInfo(validate_zone(time_zone))
    local = _local(date, start_time, zone)
    starts_at = local.astimezone(dt.UTC)
    if starts_at.astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None):
        raise UnprocessableError(
            "TIME_NOT_IN_ZONE",
            "This start time doesn't exist on that day in the tour's time zone, because the "
            "clocks go forward then. Pick another time.",
            {"date": date.isoformat(), "start_time": start_time.strftime("%H:%M")},
        )
    last_midnight = _local(date + dt.timedelta(days=duration_days or 1), dt.time(), zone)
    # A midnight inside a gap (a few zones move their clocks at midnight) becomes the next
    # real moment; that is fine for an end.
    return starts_at, last_midnight.astimezone(dt.UTC)


def zone_label(time_zone: str) -> str:
    """ "Africa/Cairo" -> "Cairo", "America/Argentina/Buenos_Aires" -> "Buenos Aires"."""
    return time_zone.rsplit("/", 1)[-1].replace("_", " ")


def local_label(moment: dt.datetime, time_zone: str) -> str:
    """ "Sat 3 Jan 2027, 09:00 (Cairo time)": how templates show a start."""
    local = moment.astimezone(ZoneInfo(time_zone))
    return f"{local:%a} {local.day} {local:%b %Y, %H:%M} ({zone_label(time_zone)} time)"


def start_of(tour: "Tour", start_time: dt.time | None = None) -> dt.time:
    """The start time a new date gets: its own, else the tour's usual one, else 09:00."""
    return start_time or tour.default_start_time or DEFAULT_START_TIME


def place(item: "TourDate", tour: "Tour") -> None:
    """Set a date's starts_at and ends_at from its date, its start time and the tour."""
    if tour.time_zone is None:
        raise ConflictError(
            "TOUR_TIME_ZONE_MISSING", "Set the tour's time zone before adding or changing dates."
        )
    item.starts_at, item.ends_at = tour_times(
        item.date, item.start_time, tour.time_zone, tour.duration_days
    )
