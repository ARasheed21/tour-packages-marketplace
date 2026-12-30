"""Two copies of the API meet the same problem: one email, as with one copy."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.alerts import COOLDOWN_SECONDS, RETRY_SECONDS, ErrorAlerts
from app.core.pauses import claim, set_pause
from app.core.worker import Sessions
from app.modules.gateway_admin.models import RateLimitCounter


class Outbox:
    def __init__(self, *, works: bool = True) -> None:
        self.works = works
        self.sent: list[str] = []

    async def send(self, to: str, subject: str, body: str) -> None:
        if not self.works:
            raise ConnectionError("no email today")
        self.sent.append(subject)


@pytest.fixture
async def sessions(engine: AsyncEngine) -> AsyncIterator[Sessions]:
    made = async_sessionmaker(engine)
    yield made
    async with made() as session:
        await session.execute(delete(RateLimitCounter))
        await session.commit()


def copy(outbox: Outbox, sessions: Sessions) -> ErrorAlerts:
    return ErrorAlerts("team@example.com", lambda: outbox, lambda: sessions)


async def test_one_of_many_gets_the_pause(sessions: Sessions) -> None:
    got = await asyncio.gather(*(claim(sessions, "error", 3600) for _ in range(8)))
    assert sum(got) == 1
    assert await claim(sessions, "another", 3600)


async def test_a_pause_ends(sessions: Sessions) -> None:
    assert await claim(sessions, "error", 3600)
    await set_pause(sessions, "error", 0)
    assert await claim(sessions, "error", 3600)


async def test_two_copies_send_one_email(sessions: Sessions) -> None:
    outbox = Outbox()
    copies = [copy(outbox, sessions) for _ in range(2)]
    await asyncio.gather(*(c.deliveries_failing(1) for c in copies))
    await copies[0].deliveries_failing(1)
    assert len(outbox.sent) == 1
    await copies[1].reset_emails_capped()  # another problem has its own pause
    assert len(outbox.sent) == 2


async def test_an_alert_that_failed_is_tried_again_soon(sessions: Sessions) -> None:
    await copy(Outbox(works=False), sessions).deliveries_failing(1)
    async with sessions() as session:
        left = await session.scalar(
            text("SELECT extract(epoch FROM expires_at - now()) FROM rate_limit_counters")
        )
    assert left is not None and RETRY_SECONDS - 30 < left <= RETRY_SECONDS


async def test_a_copy_that_dies_while_it_tells_does_not_hide_the_problem(
    sessions: Sessions,
) -> None:
    left = "SELECT extract(epoch FROM expires_at - now()) FROM rate_limit_counters"
    seen = []

    class Slow(Outbox):
        async def send(self, to: str, subject: str, body: str) -> None:
            async with sessions() as session:
                seen.append(await session.scalar(text(left)))

    await copy(Slow(), sessions).deliveries_failing(1)
    async with sessions() as session:
        seen.append(await session.scalar(text(left)))
    assert seen[0] <= RETRY_SECONDS  # what the others see if it never gets further
    assert seen[1] > COOLDOWN_SECONDS - 30


async def test_without_the_database_each_copy_tells(sessions: Sessions) -> None:
    def nothing() -> AsyncSession:
        raise ConnectionError("the database is gone")

    outbox = Outbox()
    copies = [
        ErrorAlerts("team@example.com", lambda: outbox, lambda: nothing)  # type: ignore[arg-type,return-value]
        for _ in range(2)
    ]
    for each in copies * 2:
        await each.deliveries_failing(1)
    assert len(outbox.sent) == 2


async def test_a_busy_database_does_not_hold_the_alert(
    sessions: Sessions, engine: AsyncEngine
) -> None:
    outbox = Outbox()
    async with engine.begin() as other:
        await other.execute(text("LOCK TABLE rate_limit_counters IN ACCESS EXCLUSIVE MODE"))
        async with asyncio.timeout(4):
            await copy(outbox, sessions).deliveries_failing(1)
    assert len(outbox.sent) == 1
