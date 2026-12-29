"""The receiver of traces and errors. Each test starts a process of its own: the receiver is set
up once per process."""

import gzip
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from app.core.config import Settings

PRIVATE = "mona@example.com"
BASE = {
    "database_url": "postgresql+asyncpg://u:p@db.example.com/x",
    "jwt_secret": "s" * 32,
}


class Receiver(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, status: int = 200, wait: float = 0) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.status, self.wait = status, wait
        self.got: list[tuple[str, str | None, bytes]] = []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_port}/otlp"


class _Handler(BaseHTTPRequestHandler):
    server: Receiver

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        self.server.got.append((self.path, self.headers.get("Authorization"), body))
        time.sleep(self.server.wait)
        self.send_response(self.server.status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def receiver() -> Iterator[Receiver]:
    server = Receiver()
    yield server
    server.shutdown()


def run(address: str, body: str) -> tuple[str, float]:
    """What the script wrote, and how long it took."""
    script = f"""
import asyncio, logging, structlog
from app.core import telemetry
from app.core.background import background_run
from app.core.config import Settings
from app.core.logging import configure_logging
configure_logging("INFO")
settings = Settings(
    _env_file=None, environment="local", jwt_secret="s" * 32,
    database_url="postgresql+asyncpg://u:p@localhost/x",
    otel_exporter_otlp_endpoint={address!r}, railway_git_commit_sha="abc1234567890",
    otel_exporter_otlp_headers="Authorization=Basic%20abc==",
)
telemetry.start(settings)
telemetry.start(settings)
log = structlog.get_logger()
{textwrap.dedent(body)}
asyncio.run(telemetry.stop())
"""
    began = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    return done.stdout, time.monotonic() - began


def test_a_trace_and_its_error_arrive_with_the_same_id(receiver: Receiver) -> None:
    run(
        receiver.address,
        f"""
        with background_run("worker"):
            try:
                raise ValueError({PRIVATE!r})
            except ValueError as exc:
                log.error("it_broke", exc_info=exc, to={PRIVATE!r}, job="tick")
        """,
    )
    assert {auth for _, auth, _ in receiver.got} == {"Basic abc=="}
    bodies = {path: body for path, _, body in receiver.got}
    assert sorted(bodies) == ["/otlp/v1/logs", "/otlp/v1/traces"]
    traces = ExportTraceServiceRequest.FromString(bodies["/otlp/v1/traces"])
    logs = ExportLogsServiceRequest.FromString(bodies["/otlp/v1/logs"])
    [found] = [s for r in traces.resource_spans for sc in r.scope_spans for s in sc.spans]
    [line] = [x for r in logs.resource_logs for sc in r.scope_logs for x in sc.log_records]
    assert found.name == "run worker"
    assert line.trace_id == found.trace_id
    assert line.body.string_value == "it_broke"
    assert line.severity_text == "ERROR"
    about = {a.key: a.value.string_value for a in traces.resource_spans[0].resource.attributes}
    assert about["service.name"] == "tour-packages-api"
    assert about["service.version"] == "abc123456789"
    assert about["deployment.environment.name"] == "local"
    assert not any(PRIVATE.encode() in body for body in bodies.values())


@pytest.mark.parametrize("status", [401, 503])
def test_a_receiver_that_refuses_only_costs_a_line(status: int) -> None:
    server = Receiver(status)
    out, seconds = run(server.address, 'log.error("it_broke")')
    server.shutdown()
    assert "it_broke" in out
    assert out.count("\n") < 10
    assert seconds < 10
    # Its own trouble is written here and not sent there: that would never end.
    sent = [body for path, _, body in server.got if path.endswith("logs")]
    assert all(b"library_" not in body for body in sent)


def test_a_receiver_that_hangs_does_not_hold_up_the_end() -> None:
    server = Receiver(wait=20)
    _, seconds = run(server.address, 'log.error("it_broke")\nwith background_run("x"): pass')
    server.shutdown()
    assert seconds < 8


def test_without_the_settings_nothing_starts() -> None:
    from app.core import telemetry

    telemetry.start(Settings(_env_file=None, **BASE))
    assert not telemetry.started()


@pytest.mark.parametrize(
    ("more", "message"),
    [
        ({"otel_exporter_otlp_endpoint": "https://otlp.example.com"}, "together"),
        ({"otel_exporter_otlp_headers": "Authorization=Basic%20abc"}, "together"),
        (
            {
                "otel_exporter_otlp_endpoint": "https://otlp.example.com",
                "otel_exporter_otlp_headers": "hello",
            },
            "OTEL_EXPORTER_OTLP_HEADERS",
        ),
        (
            {
                "otel_exporter_otlp_endpoint": "http://otlp.example.com",
                "otel_exporter_otlp_headers": "Authorization=Basic%20abc",
                "environment": "production",
            },
            "https",
        ),
        (
            {
                "otel_exporter_otlp_endpoint": "otlp.example.com",
                "otel_exporter_otlp_headers": "Authorization=Basic%20abc",
            },
            "https",
        ),
    ],
)
def test_settings_that_cannot_work_stop_the_start(more: dict[str, str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Settings(_env_file=None, **{**BASE, **more})


@pytest.mark.parametrize("sent", ["Authorization: Basic s3cret==", "Basic%20s3cret==", "=s3cret"])
def test_a_wrong_header_is_not_repeated(sent: str, caplog: pytest.LogCaptureFixture) -> None:
    """The host keeps the log of a failed start."""
    with pytest.raises(ValueError, match="OTEL_EXPORTER_OTLP_HEADERS") as raised:
        Settings(
            _env_file=None,
            **BASE,
            otel_exporter_otlp_endpoint="https://otlp.example.com",
            otel_exporter_otlp_headers=sent,
        )
    assert "s3cret" not in str(raised.value) + caplog.text


@pytest.mark.parametrize(
    "sent",
    [
        "Authorization=Basic%20abc==",
        "Authorization=Basic abc==",
        '"Authorization=Basic%20abc=="',
        " Authorization=Basic%20abc== ",
    ],
)
def test_the_header_works_however_it_was_copied(sent: str) -> None:
    settings = Settings(
        _env_file=None,
        **BASE,
        otel_exporter_otlp_endpoint="https://otlp.example.com/otlp/",
        otel_exporter_otlp_headers=sent,
    )
    assert settings.otlp_headers == {"authorization": "Basic abc=="}
    assert settings.otel_exporter_otlp_endpoint == "https://otlp.example.com/otlp"
