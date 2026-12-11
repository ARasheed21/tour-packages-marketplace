from datetime import UTC, date, datetime


def utc_now() -> datetime:
    return datetime.now(UTC)


def utc_today() -> date:
    """The platform's "today": the current UTC calendar date."""
    return utc_now().date()
