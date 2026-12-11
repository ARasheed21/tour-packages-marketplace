"""Wait for Postgres to accept connections (Neon free tier may be cold). Exit 1 after ~60s."""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import asyncio
import sys

from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import create_engine_from_settings

DEADLINE_SECONDS = 60


async def wait() -> int:
    engine = create_engine_from_settings(get_settings())
    delay, waited = 1.0, 0.0
    try:
        while True:
            try:
                async with engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))
                print("Database is ready.")
                return 0
            except Exception as exc:  # noqa: BLE001 - any failure means "not ready yet"
                if waited >= DEADLINE_SECONDS:
                    print(f"Database not reachable after {waited:.0f}s: {exc}", file=sys.stderr)
                    return 1
                print(f"Waiting for database ({type(exc).__name__}), retry in {delay:.0f}s")
                await asyncio.sleep(delay)
                waited += delay
                delay = min(delay * 2, 8)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(wait()))
