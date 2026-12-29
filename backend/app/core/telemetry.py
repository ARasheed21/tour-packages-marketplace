"""Where traces, warnings and errors go: a receiver for OpenTelemetry, such as Grafana Cloud
(docs/adr/0018-observability.md). Without its two settings nothing is sent.

Sending happens in threads of its own, in batches. When the receiver is slow or down, the oldest
are dropped: no request ever waits for it."""

import asyncio
import threading
import time
from uuid import uuid4

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.logs import Logger, SeverityNumber
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from app.core.config import Settings
from app.core.logging import Report, report_to

SEND_SECONDS = 5.0  # for one batch, tries included
STOP_SECONDS = 3.0  # to send the rest at the end. The host waits a little, then kills us

_SEVERITY = {
    "warning": SeverityNumber.WARN,
    "error": SeverityNumber.ERROR,
    "critical": SeverityNumber.FATAL,
}
_running: tuple[TracerProvider, LoggerProvider] | None = None


def started() -> bool:
    return _running is not None


def start(settings: Settings) -> None:
    """Once per process, as OpenTelemetry has one receiver for all of it."""
    global _running
    if settings.otel_exporter_otlp_endpoint is None or _running is not None:
        return
    base, headers = settings.otel_exporter_otlp_endpoint, settings.otlp_headers
    about = Resource.create(
        {
            "service.name": "tour-packages-api",
            "service.version": settings.version or "unknown",
            "service.instance.id": uuid4().hex,
            "deployment.environment.name": settings.environment,
        }
    )
    traces = TracerProvider(resource=about, shutdown_on_exit=False)
    traces.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(endpoint=f"{base}/v1/traces", headers=headers, timeout=SEND_SECONDS)
        )
    )
    logs = LoggerProvider(resource=about, shutdown_on_exit=False)
    logs.add_log_record_processor(
        BatchLogRecordProcessor(
            OTLPLogExporter(endpoint=f"{base}/v1/logs", headers=headers, timeout=SEND_SECONDS)
        )
    )
    trace.set_tracer_provider(traces)
    logger = logs.get_logger("app")
    report_to(lambda report: _send(logger, report))
    _running = (traces, logs)


def _send(logger: Logger, report: Report) -> None:
    logger.emit(
        timestamp=time.time_ns(),
        severity_number=_SEVERITY[report.level],
        severity_text=report.level.upper(),
        body=report.name,
        attributes=dict(report.fields),
    )


async def stop() -> None:
    """Send what is left, for a few seconds at most."""
    global _running
    if _running is None:
        return
    traces, logs = _running
    _running = None
    report_to(None)
    # Threads that don't keep the process alive: the providers may wait half a minute.
    ending = [threading.Thread(target=p.shutdown, daemon=True) for p in (traces, logs)]
    for thread in ending:
        thread.start()
    until = time.monotonic() + STOP_SECONDS
    for thread in ending:
        await asyncio.to_thread(thread.join, max(0.0, until - time.monotonic()))
