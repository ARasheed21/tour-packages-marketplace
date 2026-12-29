"""Work that no request asked for."""

from collections.abc import Iterator
from contextlib import contextmanager

import structlog
from opentelemetry.trace import Span
from uuid6 import uuid7

from app.gateway.tracing import span, trace_id_of


@contextmanager
def background_run(name: str) -> Iterator[Span]:
    """One round of background work: a trace, and an id in all of its log lines."""
    run_id = f"run_{uuid7().hex}"
    with span(f"run {name}", {"run_id": run_id}, root=True) as current:
        ids = {"run_id": run_id, "trace_id": trace_id_of(current)}
        with structlog.contextvars.bound_contextvars(**{k: v for k, v in ids.items() if v}):
            yield current
