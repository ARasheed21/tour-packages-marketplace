"""One format for every log line, and what a warning may tell the outside."""

import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
import structlog

from app.core import logging as app_logging
from app.core.background import background_run
from app.core.logging import Report, configure_logging, mask_email
from tests.tracing import Spans

PRIVATE = "mona@example.com"


@pytest.fixture
def lines(capsys: pytest.CaptureFixture[str]) -> Iterator[Any]:
    configure_logging("INFO")
    capsys.readouterr()
    yield lambda: [json.loads(line) for line in capsys.readouterr().out.splitlines()]


@pytest.fixture
def reports() -> Iterator[list[Report]]:
    configure_logging("INFO")
    sent: list[Report] = []
    app_logging.report_to(sent.append)
    yield sent
    app_logging.report_to(None)


def test_mask_email() -> None:
    assert mask_email("ahmed@example.com") == "a***@example.com"


def test_mask_email_without_at_sign() -> None:
    assert mask_email("garbage") == "***"


@pytest.mark.parametrize("name", ["some.library", "uvicorn", "uvicorn.error"])
def test_a_library_writes_the_same_lines(name: str, lines: Any) -> None:
    with structlog.contextvars.bound_contextvars(request_id="req_1"):
        logging.getLogger(name).warning("The %s broke", "pump")
    [line] = lines()
    assert line["event"] == "The pump broke"
    assert line["level"] == "warning"
    assert line["logger"] == name
    assert line["request_id"] == "req_1"
    assert line["timestamp"].endswith("Z")


def test_uvicorn_writes_no_query_strings(lines: Any) -> None:
    """`--no-access-log` only takes its handlers away, so passing its lines on would undo it."""
    access = logging.getLogger("uvicorn.access")
    access.info('%s - "%s %s" %d', "10.0.0.1", "GET", f"/x?email={PRIVATE}", 200)
    assert lines() == []


def test_an_error_of_a_library_is_one_line_without_row_values(lines: Any) -> None:
    try:
        raise ValueError(f"duplicate key\nDETAIL:  Key (email)=({PRIVATE}) already exists.")
    except ValueError:
        logging.getLogger("some.library").exception("It broke")
    [line] = lines()
    assert "ValueError" in line["exception"]
    assert PRIVATE not in line["exception"]


def test_configuring_twice_does_not_write_twice(lines: Any) -> None:
    configure_logging("INFO")
    logging.getLogger("some.library").warning("once")
    assert len(lines()) == 1


def test_background_work_has_an_id_of_its_own(lines: Any, spans: Spans) -> None:
    log = structlog.get_logger()
    for _ in range(2):
        with background_run("worker"):
            log.info("inside")
    log.info("outside")
    first, second, outside = lines()
    assert first["run_id"].startswith("run_")
    assert first["run_id"] != second["run_id"]
    assert "run_id" not in outside and "trace_id" not in outside
    runs = [span for span in spans.all() if span.name == "run worker"]
    assert [format(run.context.trace_id, "032x") for run in runs] == [
        first["trace_id"],
        second["trace_id"],
    ]
    assert runs[0].attributes is not None and runs[0].attributes["run_id"] == first["run_id"]


def test_only_warnings_and_errors_are_reported(reports: list[Report]) -> None:
    log = structlog.get_logger()
    log.info("fine")
    log.warning("odd")
    log.error("broken")
    assert [(r.level, r.name) for r in reports] == [("warning", "odd"), ("error", "broken")]


def test_a_report_holds_only_known_fields(reports: list[Report]) -> None:
    structlog.get_logger().warning(
        "delivery_failed",
        request_id="req_1",
        provider="mailjet",
        code="HTTP_500",
        attempts=3,
        user_id="0190",
        to="m***@example.com",
        path="/api/v1/x?email=y",
        something_new="hello",
    )
    assert dict(reports[0].fields) == {
        "request_id": "req_1",
        "provider": "mailjet",
        "code": "HTTP_500",
        "attempts": 3,
    }


@pytest.mark.parametrize(
    "value", [PRIVATE, "Key (email) exists", "+20 100 123 4567", "x" * 300, "a\nb"]
)
def test_a_known_field_with_free_text_is_hidden(value: str, reports: list[Report]) -> None:
    structlog.get_logger().warning("search_ai_failed", reason=value, error=value)
    assert dict(reports[0].fields) == {"reason": "[hidden]", "error": "[hidden]"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("page", "/tours/:tourId/:slug?"),
        ("page", "/admin/*"),
        ("place", "/assets/TourPage-B1x_9.js:10:2417"),
        ("model", "@cf/google/gemma-4-26b-a4b-it"),
        ("error", "TimeoutError"),
        ("used_mb", 712.5),
    ],
)
def test_names_of_our_own_arrive(field: str, value: Any, reports: list[Report]) -> None:
    structlog.get_logger().warning("something", **{field: value})
    assert reports[0].fields == {field: value}


def test_an_odd_event_name_is_not_repeated(reports: list[Report]) -> None:
    structlog.get_logger().warning(f"Could not write to {PRIVATE}")
    assert reports[0].name == "unnamed"


def test_an_exception_leaves_types_and_places_only(reports: list[Report]) -> None:
    def deep() -> None:
        try:
            raise ValueError(PRIVATE)
        except ValueError as exc:
            raise RuntimeError(f"for {PRIVATE}") from exc

    try:
        deep()
    except RuntimeError as exc:
        structlog.get_logger().error("by_value", exc_info=exc)
        structlog.get_logger().error("by_flag", exc_info=True)
        logging.getLogger("some.library").exception("Could not write to %s", PRIVATE)
    for report in reports:
        assert report.fields["exception.type"] == "RuntimeError"
        stack = str(report.fields["exception.stacktrace"])
        assert "tests/unit/test_logging.py" in stack and "in deep" in stack
        assert "caused by ValueError" in stack
        assert PRIVATE not in repr(report)
    assert reports[2].name == "library_error"
    assert reports[2].fields["logger"] == "some.library"


@pytest.mark.parametrize(
    ("file", "short"),
    [
        ("C:\\Users\\Mona\\tours\\backend\\app\\main.py", "app/main.py"),
        (
            "C:\\Users\\Mona\\.venv\\Lib\\site-packages\\starlette\\routing.py",
            "starlette/routing.py",
        ),
        ("/usr/lib/python3.12/asyncio/tasks.py", "tasks.py"),
    ],
)
def test_a_place_never_names_the_computers_owner(file: str, short: str) -> None:
    assert app_logging.short_path(file, "C:\\Users\\Mona\\tours\\backend") == short


def test_an_error_that_causes_itself_ends(reports: list[Report]) -> None:
    first, second = ValueError(), KeyError()
    first.__cause__, second.__cause__ = second, first
    structlog.get_logger().error("circle", exc_info=first)
    assert len(str(reports[0].fields["exception.stacktrace"])) < 2000


@pytest.mark.parametrize("name", ["opentelemetry.sdk", "urllib3.connectionpool", "requests"])
def test_the_senders_own_trouble_is_not_sent(name: str, reports: list[Report], lines: Any) -> None:
    logging.getLogger(name).error("no answer")
    assert reports == []
    assert len(lines()) == 1


def test_a_reporter_that_breaks_does_not_stop_the_caller(lines: Any) -> None:
    def broken(_: Report) -> None:
        raise RuntimeError

    app_logging.report_to(broken)
    try:
        structlog.get_logger().error("still_written")
    finally:
        app_logging.report_to(None)
    assert [line["event"] for line in lines()] == ["still_written"]
