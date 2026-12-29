"""Database queries as parts of a trace. Only inside one: looking for work is not worth its own."""

import re
from typing import Any

from opentelemetry.trace import Span
from sqlalchemy import event
from sqlalchemy.engine import Connection, Dialect, ExceptionContext, ExecutionContext
from sqlalchemy.ext.asyncio import AsyncEngine

from app.gateway.tracing import SpanKind, failed, is_tracing, span, tracer

_SPAN = "_trace_span"
_OPERATION = re.compile(r"\s*([A-Za-z]+)")
_TABLE = re.compile(r"\b(?:FROM|INTO|UPDATE|JOIN)\s+(?:ONLY\s+)?\"?([a-z_][a-z0-9_]*)", re.I)


def _name(statement: str) -> str:
    """`SELECT tours`: the operation and the first table. The rest could hold a value."""
    operation = _OPERATION.match(statement)
    table = _TABLE.search(statement)
    return " ".join(
        part for part in (operation and operation[1].upper(), table and table[1]) if part
    )


def trace_queries(engine: AsyncEngine) -> None:
    target = engine.sync_engine
    event.listen(target, "before_cursor_execute", _start)
    event.listen(target, "after_cursor_execute", _end)
    event.listen(target, "handle_error", _fail)
    event.listen(target, "do_connect", _connect)


def _start(
    _: Connection,
    __: Any,
    statement: str,
    ___: Any,
    context: ExecutionContext | None,
    ____: bool,
) -> None:
    if context is not None and is_tracing():
        # Not the current span: the event ends in another call, or in none.
        started = tracer.start_span(
            _name(statement) or "query",
            kind=SpanKind.CLIENT,
            attributes={"db.system.name": "postgresql"},
        )
        setattr(context, _SPAN, started)


def _take(context: ExecutionContext | None) -> Span | None:
    return context.__dict__.pop(_SPAN, None) if context is not None else None


def _end(
    _: Connection, __: Any, ___: str, ____: Any, context: ExecutionContext | None, _____: bool
) -> None:
    if (started := _take(context)) is not None:
        started.end()


def _fail(error: ExceptionContext) -> None:
    """Also when it was cancelled, because the time ran out or the visitor left."""
    if (started := _take(error.execution_context)) is not None:
        failed(started, type(error.original_exception).__name__)
        code = getattr(error.original_exception, "sqlstate", None)
        if isinstance(code, str):
            started.set_attribute("db.response.status_code", code)
        started.end()


def _connect(dialect: Dialect, _: Any, args: Any, params: Any) -> Any:
    if not is_tracing():
        return None  # SQLAlchemy connects by itself
    with span("connect to database", kind=SpanKind.CLIENT):
        return dialect.connect(*args, **params)
