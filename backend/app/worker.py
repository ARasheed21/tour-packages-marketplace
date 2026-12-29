"""The notifications worker as its own process, for when the API does not run it inline.

    python -m app.worker

Set NOTIFICATIONS_WORKER=off on the API then. Commits in the API process cannot wake this
process, so it also looks for work every POLL_SECONDS (spec D§9.5).
"""

import asyncio
from contextlib import suppress

from app.core import telemetry
from app.main import create_app

POLL_SECONDS = 60


async def _poll(wakeup: asyncio.Event) -> None:
    while True:
        await asyncio.sleep(POLL_SECONDS)
        wakeup.set()


async def main() -> None:
    app = create_app()
    wakeup: asyncio.Event = app.state.notification_wakeup
    poller = asyncio.create_task(_poll(wakeup))
    try:
        await app.state.worker.run_forever(wakeup)
    finally:
        poller.cancel()
        with suppress(asyncio.CancelledError):
            await poller
        await app.state.engine.dispose()
        await telemetry.stop()


if __name__ == "__main__":
    with suppress(KeyboardInterrupt):
        asyncio.run(main())
