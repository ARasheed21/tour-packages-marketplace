"""Apply the migrations at startup.

After a rollback the database can be ahead of this version of the code. Migrations only ever add
things that older code can live with, so then it starts without touching the database, instead of
refusing to start because it does not know the newer migration."""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from app.core.config import get_settings
from app.core.db import create_engine_from_settings

BACKEND_DIR = Path(__file__).resolve().parents[1]


async def applied_revisions() -> set[str]:
    engine = create_engine_from_settings(get_settings())
    try:
        async with engine.connect() as conn:
            return await conn.run_sync(
                lambda sync: set(MigrationContext.configure(sync).get_current_heads())
            )
    finally:
        await engine.dispose()


def main() -> int:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    known = {script.revision for script in ScriptDirectory.from_config(config).walk_revisions()}
    if unknown := asyncio.run(applied_revisions()) - known:
        print(f"The database is ahead of this version ({', '.join(unknown)}). Leaving it as it is.")
        return 0
    command.upgrade(config, "head")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
