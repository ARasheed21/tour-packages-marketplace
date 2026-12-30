"""Runs in the API's container: what it costs to count in the database, as JSON.

    python counts.py         one sign-in after the other, and then as many as its connections allow
    python counts.py busy    as many as the database allows"""

import asyncio
import json
import statistics
import sys
import time
import uuid

sys.path.insert(0, "/app")

from app import rate_policies
from app.core.config import get_settings
from app.core.db import create_counts_engine, create_engine_from_settings, create_sessionmaker
from app.gateway import PostgresStore, RateLimiter

SECONDS = 5


async def sign_in(limiter: RateLimiter) -> None:
    email = f"{uuid.uuid4()}@example.com"
    await limiter.hit_all(
        (rate_policies.LOGIN, ("10.0.0.1", email)), (rate_policies.LOGIN_PER_EMAIL, (email,))
    )


async def as_many(limiter: RateLimiter, at_once: int) -> int:
    until, done = time.monotonic() + SECONDS, 0

    async def go_on() -> None:
        nonlocal done
        while time.monotonic() < until:
            await sign_in(limiter)
            done += 1

    await asyncio.gather(*(go_on() for _ in range(at_once)))
    return done


async def main() -> None:
    settings, busy = get_settings(), "busy" in sys.argv
    engine = (
        create_engine_from_settings(
            settings, pool_size=20, max_overflow=0, isolation_level="AUTOCOMMIT"
        )
        if busy
        else create_counts_engine(settings)
    )
    limiter = RateLimiter(store=PostgresStore(create_sessionmaker(engine)))
    limiter._own = None  # type: ignore[assignment]  # what the database can't do has to fail here
    await sign_in(limiter)
    if busy:
        print(json.dumps({"counts": await as_many(limiter, 20)}))
    else:
        times = []
        for _ in range(100):
            started = time.perf_counter()
            await sign_in(limiter)
            times.append((time.perf_counter() - started) * 1000)
        per_second = await as_many(limiter, 3) / SECONDS
        print(json.dumps({"ms": statistics.median(times), "per_second": per_second}))
    await engine.dispose()


asyncio.run(main())
