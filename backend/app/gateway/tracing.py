"""Traces: what one request did, step by step (docs/adr/0018-observability.md).

Only the OpenTelemetry *API*, which does nothing until the app sets up a receiver. Spans leave
this machine, so they hold names we chose and numbers: never an address, a value, or the message
of an error, which can quote any of them."""

import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager

from fastapi.telemetry import TelemetryConfig
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import Link, Span, SpanContext, SpanKind, Status, StatusCode, TraceFlags

__all__ = [
    "native_telemetry_off",
    "SpanKind",
    "current_traceparent",
    "failed",
    "is_tracing",
    "link_to",
    "span",
    "trace_id_of",
    "tracer",
]

# For `FastAPI(telemetry=...)`. FastAPI turns its own on by itself once there is a receiver, with
# the full address of every request and the message of every exception.
native_telemetry_off: TelemetryConfig = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
    "auto_configure": False,
}

tracer = trace.get_tracer("app")

Value = str | int | float | bool
_TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")


@contextmanager
def span(
    name: str,
    attributes: Mapping[str, Value] | None = None,
    *,
    kind: SpanKind = SpanKind.INTERNAL,
    links: Sequence[Link] = (),
    root: bool = False,
) -> Iterator[Span]:
    """Whatever happens inside is a part of it. `root`: the start of a trace of its own."""
    with tracer.start_as_current_span(
        name,
        context=Context() if root else None,
        kind=kind,
        attributes=attributes,
        links=links,
        record_exception=False,  # it would send the message
        set_status_on_exception=False,
    ) as current:
        try:
            yield current
        except BaseException as exc:
            failed(current, type(exc).__name__)
            raise


def failed(current: Span, error_type: str) -> None:
    current.set_status(Status(StatusCode.ERROR))
    current.set_attribute("error.type", error_type)


def is_tracing() -> bool:
    """Whether the work around this is being traced."""
    return trace.get_current_span().is_recording()


def trace_id_of(current: Span) -> str | None:
    context = current.get_span_context()
    return trace.format_trace_id(context.trace_id) if context.is_valid else None


def current_traceparent() -> str | None:
    """Where we are now, to keep with work that is done later."""
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return None
    ids = f"{trace.format_trace_id(context.trace_id)}-{trace.format_span_id(context.span_id)}"
    return f"00-{ids}-{context.trace_flags:02x}"


def link_to(traceparent: object) -> list[Link]:
    """To the span that `current_traceparent` named. None for anything else."""
    found = _TRACEPARENT.match(traceparent) if isinstance(traceparent, str) else None
    if found is None:
        return []
    trace_id, span_id, flags = (int(part, 16) for part in found.groups())
    context = SpanContext(trace_id, span_id, is_remote=True, trace_flags=TraceFlags(flags))
    return [Link(context)] if context.is_valid else []
