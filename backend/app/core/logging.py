import logging
import re
import sys
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

import structlog
from structlog.stdlib import ProcessorFormatter
from structlog.typing import EventDict, WrappedLogger

_ROW_VALUES = re.compile(
    r"DETAIL:.*?(?=\n\[SQL: |\n\nThe above exception|\n\nDuring handling|\Z)", re.DOTALL
)


@dataclass(frozen=True)
class Report:
    """A warning or an error as it leaves this machine: without personal data."""

    level: str
    name: str
    fields: Mapping[str, str | int | float | bool]


# The only fields a report may hold, so that a new one stays here until somebody decided. No ids of
# people, bookings or payments, no address a visitor asked for, no text a person wrote.
# fmt: off
_REPORTED = frozenset({
    "request_id", "trace_id", "run_id", "caused_by", "job",
    "service", "gateway", "provider", "channel", "model", "event_type", "source", "store",
    "outcome", "status", "code", "error", "error_type", "error_code", "reason",
    "action", "field", "method", "route",
    "attempt", "attempts", "errors_in_a_row", "count", "sent", "size", "index",
    "used_bytes", "used_mb", "limit_mb",
    "kind", "name", "page", "version", "place",
})
# fmt: on
# One word, such as TimeoutError, /tours/:slug? or index-B1x.js:10:2. Text could hold anything.
_WORD = re.compile(r"@?[\w.:/*-]{1,200}\??", re.ASCII)
_EVENT = re.compile(r"[a-z][a-z0-9_]{0,63}")
_LEVELS = frozenset({"warning", "error", "critical"})
# What sends the reports. Its own trouble, sent through itself, would never end.
_SENDERS = ("opentelemetry", "urllib3", "requests")
_ROOT = str(Path(__file__).resolve().parents[2])

_report: Callable[[Report], None] | None = None


def report_to(receiver: Callable[[Report], None] | None) -> None:
    """Hand every warning and error to `receiver` too. It must be quick: requests wait for it."""
    global _report
    _report = receiver


def _word(value: object) -> str | int | float | bool:
    if isinstance(value, bool | int | float):
        return value
    return value if isinstance(value, str) and _WORD.fullmatch(value) else "[hidden]"


def short_path(file: str, root: str = _ROOT) -> str:
    """Below our folder or the library's. The whole path can name the owner of the computer."""
    file, root = file.replace("\\", "/"), root.replace("\\", "/") + "/"
    if "/site-packages/" in file:  # first: it can be inside our folder
        return file.rpartition("/site-packages/")[2]
    return file[len(root) :] if file.startswith(root) else file.rpartition("/")[2]


def _frames(exc: BaseException) -> str:
    """Where it happened and which kinds of errors, without their messages: those quote values."""
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen and len(seen) < 4:
        seen.add(id(current))
        parts.append(("caused by " if parts else "") + type(current).__name__)
        for frame in traceback.extract_tb(current.__traceback__)[-15:]:
            parts.append(f"  {short_path(frame.filename)}:{frame.lineno} in {frame.name}")
        current = current.__cause__ or (
            None if current.__suppress_context__ else current.__context__
        )
    return "\n".join(parts)


def _exception(found: object) -> BaseException | None:
    if isinstance(found, BaseException):
        return found
    if isinstance(found, tuple):
        return found[1] if len(found) == 3 else None
    return sys.exc_info()[1] if found else None


def _send_report(_: WrappedLogger, __: str, event: EventDict) -> EventDict:
    """Before the exception becomes text, which holds its message."""
    logger = event.get("logger")
    if (
        _report is None
        or event.get("level") not in _LEVELS
        or (isinstance(logger, str) and logger.split(".")[0] in _SENDERS)
    ):
        return event
    try:
        name = str(event.get("event"))
        fields = {
            key: _word(value)
            for key, value in event.items()
            if key in _REPORTED and value is not None
        }
        if isinstance(logger, str):  # a library: its text can hold anything
            name = "library_error"
            fields["logger"] = _word(logger)
        elif not _EVENT.fullmatch(name):
            name = "unnamed"
        if (exc := _exception(event.get("exc_info"))) is not None:
            fields["exception.type"] = type(exc).__name__
            fields["exception.stacktrace"] = _frames(exc)
        _report(Report(event["level"], name, fields))
    except Exception:  # reporting must never break what it reports, nor log and start again
        event["report_failed"] = True
    return event


def _hide_row_values(_: WrappedLogger, __: str, event: EventDict) -> EventDict:
    """PostgreSQL quotes the row that broke a constraint, with emails and phone numbers."""
    if isinstance(text := event.get("exception"), str):
        event["exception"] = _ROW_VALUES.sub("DETAIL: [hidden]", text)
    return event


class _JsonLines(logging.StreamHandler[TextIO]):
    """The lines of Python's own logging (libraries, uvicorn) in the format of ours."""

    def __init__(self, formatter: logging.Formatter) -> None:
        super().__init__(sys.stdout)
        self.setFormatter(formatter)

    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stdout  # whichever it is by now
        super().emit(record)


def configure_logging(level: str = "INFO") -> None:
    """One JSON object per line, with an ISO time in UTC, whoever writes it."""
    chosen = logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    written: list[Any] = [
        _send_report,
        structlog.processors.format_exc_info,
        _hide_row_values,
        structlog.processors.JSONRenderer(default=str),
    ]
    root = logging.getLogger()
    for handler in root.handlers[:]:
        if isinstance(handler, _JsonLines):
            root.removeHandler(handler)
    root.addHandler(
        _JsonLines(
            ProcessorFormatter(
                foreign_pre_chain=[*shared, structlog.stdlib.add_logger_name],
                processors=[ProcessorFormatter.remove_processors_meta, *written],
            )
        )
    )
    root.setLevel(chosen)
    # uvicorn brings its own handlers, with a format of their own.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        theirs = logging.getLogger(name)
        theirs.handlers.clear()
        # Not its line for each request, which has the query string. We write our own.
        theirs.propagate = name != "uvicorn.access"
    # It logs every address it calls, and the address of the email script is better kept private.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    structlog.configure(
        processors=[*shared, *written],
        wrapper_class=structlog.make_filtering_bound_logger(chosen),
        cache_logger_on_first_use=True,
    )


def mask_email(email: str) -> str:
    """Mask an email for logs: keep the first character and the domain."""
    local, sep, domain = email.partition("@")
    if not sep or not local:
        return "***"
    return f"{local[0]}***@{domain}"
