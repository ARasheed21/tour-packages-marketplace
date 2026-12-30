import asyncio
import logging
from logging.config import fileConfig

from alembic import context
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.core.config import get_settings
from app.core.db import with_checked_server
from app.models_registry import Base

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
log = logging.getLogger("alembic.env")


def _url() -> str:
    return str(config.attributes.get("database_url") or get_settings().database_url)


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


# Copies of the API that start together all want to apply the migrations. The first one holds this
# lock until it is done. The others wait, and then find nothing to do. That can take as long as the
# longest migration. The one with the lock does nothing on this connection meanwhile, and hosts end
# such a transaction, so the second setting forbids it.
GATE_SETTINGS = text(
    "SELECT set_config('lock_timeout', '15min', true),"
    " set_config('idle_in_transaction_session_timeout', '0', true)"
)
ONE_AT_A_TIME = text("SELECT pg_advisory_xact_lock(hashtext('migrations'))")


def _do_run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


# The site runs on while a migration waits for a table that something is reading, such as the daily
# backup, and every query after it waits behind it. So it waits a moment only, lets them pass, and
# tries again. If the table never gets free the deploy fails, and the version before stays.
LOCK_TIMEOUT = "2s"
LOCK_PAUSE_SECONDS = 3.0
LOCK_ATTEMPTS = 30  # two and a half minutes together
_TRY_AGAIN = ("55P03", "40P01")  # lock_not_available, deadlock_detected


async def run_migrations_online() -> None:
    url, checked = with_checked_server(_url(), hosted=get_settings().hosted)
    limits = {"server_settings": {"lock_timeout": LOCK_TIMEOUT}}
    engine = create_async_engine(url, connect_args={**checked, **limits})
    try:
        # The lock has a connection of its own: some migrations commit half way.
        async with engine.connect() as gate:
            await gate.execute(GATE_SETTINGS)
            await gate.execute(ONE_AT_A_TIME)
            await _migrate(engine)
    finally:
        await engine.dispose()


async def _migrate(engine: AsyncEngine) -> None:
    left: int = config.attributes.get("lock_attempts", LOCK_ATTEMPTS)
    while True:
        left -= 1
        try:
            async with engine.connect() as connection:
                await connection.run_sync(_do_run)
            return
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) not in _TRY_AGAIN or left <= 0:
                raise
            log.warning("A table is in use. The migrations start again (%d tries left)", left)
        await asyncio.sleep(LOCK_PAUSE_SECONDS)


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
