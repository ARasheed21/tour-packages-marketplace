import logging
import re
import sys

import structlog
from structlog.typing import EventDict, WrappedLogger

_ROW_VALUES = re.compile(
    r"DETAIL:.*?(?=\n\[SQL: |\n\nThe above exception|\n\nDuring handling|\Z)", re.DOTALL
)


def _hide_row_values(_: WrappedLogger, __: str, event: EventDict) -> EventDict:
    """PostgreSQL quotes the row that broke a constraint, with emails and phone numbers."""
    if isinstance(text := event.get("exception"), str):
        event["exception"] = _ROW_VALUES.sub("DETAIL: [hidden]", text)
    return event


def configure_logging(level: str = "INFO") -> None:
    """Configure structlog to emit JSON lines with ISO UTC timestamps."""
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level.upper())
    # It logs every address it calls, and the address of the email script is better kept private.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            _hide_row_values,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )


def mask_email(email: str) -> str:
    """Mask an email for logs: keep the first character and the domain."""
    local, sep, domain = email.partition("@")
    if not sep or not local:
        return "***"
    return f"{local[0]}***@{domain}"
