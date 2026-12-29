import ssl
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from fastapi import Request
from sqlalchemy import DateTime, MetaData, Select, func, select
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import IntegrityError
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


def create_engine_from_settings(settings: Settings) -> AsyncEngine:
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
            "timeout": 10,
            "command_timeout": 30,
            # A slow statement must not outlive its request: one second under the gateway's
            # request budget. Set per connection, so it costs no round trip.
            "server_settings": {"statement_timeout": str(statement_timeout_ms(settings))},
        },
    )
    trace_queries(engine)
    return engine


def statement_timeout_ms(settings: Settings) -> int:
    return int((settings.request_budget_seconds - 1) * 1000)


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Request-scoped session. Services own commit; unhandled errors roll back on close."""
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        yield session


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
