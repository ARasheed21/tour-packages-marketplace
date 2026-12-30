import asyncio
import ssl
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import asyncpg  # type: ignore[import-untyped]
from fastapi import Request
from sqlalchemy import DateTime, MetaData, Select, event, func, select
from sqlalchemy.engine import URL, ExceptionContext, make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from uuid6 import uuid7

from app.core.config import Settings
from app.core.db_tracing import trace_queries

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {datetime: DateTime(timezone=True)}


class UUIDPkMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class TimestampMixin(CreatedAtMixin):
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


def with_checked_server(url: str, *, hosted: bool) -> tuple[URL, dict[str, Any]]:
    """The address, and the connect_args that check who answers there: the server's certificate
    and its name. `sslmode=require`, which hosts show, only encrypts, so anyone who can redirect
    the connection would get the password. When hosted there is no way around the check."""
    parsed = make_url(url)
    mode = parsed.query.get("ssl")
    if not hosted and mode not in ("require", "verify-ca", "verify-full"):
        return parsed, {}
    return parsed.difference_update_query(["ssl"]), {"ssl": ssl.create_default_context()}


# Seconds that a connection gets to say goodbye. SQLAlchemy gives it 2, on top of the time that a
# request already waited, and a database that doesn't answer uses all of them.
GOODBYE_SECONDS = 0.3


class DatabaseUnavailable(Exception):
    """The database can't be reached, or doesn't answer any more."""


class _Connection(asyncpg.Connection):  # type: ignore[misc]
    async def close(self, *, timeout: float | None = None) -> None:  # noqa: ASYNC109
        """SQLAlchemy names a time only when it gives a connection up, for example because its
        request was cancelled. If that doesn't work in time, it just drops the connection."""
        if timeout is None:
            await super().close()
            return
        async with asyncio.timeout(min(timeout, GOODBYE_SECONDS)):
            await super().close(timeout=timeout)


async def _connect(*args: Any, **params: Any) -> asyncpg.Connection:
    try:
        return await asyncpg.connect(*args, connection_class=_Connection, **params)
    except ssl.SSLCertVerificationError:
        raise  # somebody else answers there, or a setting is wrong: not a thing that passes
    except (
        OSError,  # with TimeoutError
        asyncpg.InterfaceError,
        asyncpg.PostgresConnectionError,
        asyncpg.CannotConnectNowError,
        asyncpg.TooManyConnectionsError,
    ) as exc:
        raise DatabaseUnavailable(type(exc).__name__) from exc


def _no_answer(error: ExceptionContext) -> None:
    """A question took longer than `command_timeout`, or its connection broke. The pool's own
    check of a connection doesn't come by here, but a request's time is over before that one's."""
    if isinstance(error.original_exception, OSError):
        error.is_disconnect = True  # nobody knows what this connection would say next
        raise DatabaseUnavailable(type(error.original_exception).__name__)


def is_unavailable(exc: BaseException) -> bool:
    return isinstance(exc, DatabaseUnavailable) or (
        isinstance(exc, DBAPIError) and exc.connection_invalidated
    )


def took_too_long(exc: DBAPIError) -> bool:
    """Postgres stopped the statement, because of `statement_timeout`."""
    return bool(getattr(exc.orig, "sqlstate", None) == asyncpg.QueryCanceledError.sqlstate)


def create_engine_from_settings(settings: Settings, **options: Any) -> AsyncEngine:
    url, checked = with_checked_server(settings.database_url, hosted=settings.hosted)
    # hide_parameters: error messages end up in the logs, and the values are personal data.
    engine = create_async_engine(
        url,
        pool_pre_ping=True,
        pool_timeout=10,
        hide_parameters=True,
        # Seconds. A database that hangs must not hold requests forever.
        connect_args={
            **checked,
            "async_creator_fn": _connect,
            "timeout": 10,
            "command_timeout": 30,
            # A slow statement must not outlive its request: one second under the gateway's
            # request budget. Set per connection, so it costs no round trip.
            "server_settings": {"statement_timeout": str(statement_timeout_ms(settings))},
        },
        **options,
    )
    trace_queries(engine)
    event.listen(engine.sync_engine, "handle_error", _no_answer)
    return engine


# The connections that count requests for all copies of the API (app/gateway/ratelimit.py). A few
# are enough, because each count is one short statement. docs/runbooks/copies.md adds them up.
COUNTS_CONNECTIONS = 3


def create_counts_engine(settings: Settings) -> AsyncEngine:
    """Autocommit: a count is one statement, and holds its row no longer than that."""
    return create_engine_from_settings(
        settings, pool_size=COUNTS_CONNECTIONS, max_overflow=0, isolation_level="AUTOCOMMIT"
    )


def statement_timeout_ms(settings: Settings) -> int:
    return int((settings.request_budget_seconds - 1) * 1000)


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Request-scoped session. Services own commit; unhandled errors roll back on close."""
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        try:
            yield session
        except asyncio.CancelledError:
            # The request's time is up. A polite rollback would wait for the database once more, and
            # one that doesn't answer never lets go. Postgres rolls back when the connection ends.
            # The price is a new connection, also when something else was slow.
            await session.invalidate()
            raise


def violated_constraint(exc: IntegrityError) -> str | None:
    """The name of the database constraint behind an IntegrityError, if the driver gives one."""
    return getattr(exc.orig.__cause__, "constraint_name", None) if exc.orig else None


def contains_pattern(text: str) -> str:
    """An ILIKE pattern that finds this text literally. Use it with a backslash as escape."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def count_rows(session: AsyncSession, stmt: Select[Any]) -> int:
    """How many rows a statement would return."""
    counted = select(func.count()).select_from(stmt.order_by(None).subquery())
    return (await session.execute(counted)).scalar_one()
