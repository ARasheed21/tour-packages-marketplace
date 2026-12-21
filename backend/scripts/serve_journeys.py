"""Serve the API with a fresh database for the website's browser tests (frontend/e2e).

    python scripts/serve_journeys.py

Drops and recreates the database in E2E_DATABASE_URL, fills it with the sample data and an
admin, and serves it on E2E_API_PORT. It refuses any database whose name does not end in _e2e."""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import asyncio
import os
import shutil
import sys
import tempfile

import asyncpg
from sqlalchemy.engine import URL, make_url

DEFAULT_URL = "postgresql+asyncpg://tpm:tpm@localhost:5433/tpm_e2e"
ADMIN_EMAIL = "e2e-admin@example.com"
# Only ever in this database, which lives on a developer's machine or a CI runner.
PASSWORD = "Passw0rd!"


def refuse_reason(url: URL) -> str | None:
    if url.host not in ("localhost", "127.0.0.1", "::1"):
        return "E2E_DATABASE_URL does not point at this machine."
    if not (url.database or "").replace("_", "").isalnum() or not str(url.database).endswith(
        "_e2e"
    ):
        return "The name of the database in E2E_DATABASE_URL must end in _e2e: it gets deleted."
    if url.query:  # it can name another host and database
        return "E2E_DATABASE_URL must not have anything after a question mark."
    return None


async def recreate(url: URL) -> None:
    connection = await asyncpg.connect(
        host=url.host, port=url.port, user=url.username, password=url.password, database="postgres"
    )
    try:
        # The name was checked above: letters, digits and underscores.
        await connection.execute(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
        await connection.execute(f'CREATE DATABASE "{url.database}"')
    finally:
        await connection.close()


async def fill() -> None:
    from app.core.config import get_settings
    from app.core.db import create_engine_from_settings, create_sessionmaker
    from app.core.storage import LocalStorage
    from scripts.create_admin import create_admin
    from scripts.seed import seed

    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        async with create_sessionmaker(engine)() as session:
            await create_admin(session, ADMIN_EMAIL, PASSWORD, "Journey Admin")
            storage = LocalStorage(settings.media_root, settings.media_base_url)
            await seed(session, storage, PASSWORD)
    finally:
        await engine.dispose()


def main() -> int:
    url = make_url(os.environ.get("E2E_DATABASE_URL", DEFAULT_URL))
    if reason := refuse_reason(url):
        print(reason, file=sys.stderr)
        return 2
    from app.core.config import Settings

    # Always the same folder: whoever stops this gives it no time to tidy up.
    folder = _Path(tempfile.gettempdir()) / "tpm-journeys"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(exist_ok=True)
    # Away from the developer's .env, whose settings could send real emails.
    os.chdir(folder)
    for setting in Settings.model_fields:  # also not from the shell
        os.environ.pop(setting.upper(), None)
    os.environ |= {
        "ENVIRONMENT": "test",  # without rate limits
        "DATABASE_URL": url.render_as_string(hide_password=False),
        "JWT_SECRET": "only-for-browser-tests-on-this-machine",
        "REFRESH_COOKIE_SECURE": "false",
        # As hosted: only the website's server may call the API (frontend/playwright.config.ts).
        "EDGE_SECRETS": "only-for-browser-tests-on-this-machine",
        "ORIGIN_LOCK": "enforce",
        "LOG_LEVEL": "WARNING",
        "MEDIA_ROOT": str(folder / "media"),
        "MEDIA_LOCAL_PRIVATE_ROOT": str(folder / "media-private"),
        # The website's security headers allow photos from https only. The tests answer
        # this address themselves.
        "MEDIA_BASE_URL": "https://photos.example/media",
    }
    asyncio.run(recreate(url))

    import uvicorn

    from app.main import create_app
    from scripts.migrate import main as migrate

    migrate()
    asyncio.run(fill())
    port = int(os.environ.get("E2E_API_PORT", "8010"))
    uvicorn.run(create_app(), host="127.0.0.1", port=port, access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
