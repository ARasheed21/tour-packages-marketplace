"""The generic background worker (spec D§9.5): no database work while nothing is due."""

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.events import Envelope, Recipient, TourApprovedData
from app.core.config import get_settings
from app.core.outbox import OutboxEvent, OutboxRelay, OutboxStatus, publish
from app.core.worker import (
    ERROR_PAUSE,
    IDLE_HORIZON,
    MAX_ERRORS_IN_A_ROW,
    Sessions,
    StepResult,
    Worker,
)
from app.main import create_app

T0 = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)


class CountingSessions(async_sessionmaker[AsyncSession]):
    """A sessionmaker that counts the sessions opened through it."""

    opened = 0

    def __call__(self, **kw: Any) -> AsyncSession:
        self.opened += 1
        return super().__call__(**kw)


class SpyEvent(asyncio.Event):
    """Tells the test each time the worker starts waiting for it."""

    def __init__(self) -> None:
        super().__init__()
        self.waits: asyncio.Queue[None] = asyncio.Queue()

    async def wait(self) -> bool:
        self.waits.put_nowait(None)
        return await super().wait()


@dataclass
class FakeTime:
    now: datetime = T0
    slept: list[float] = field(default_factory=list)

    def clock(self) -> datetime:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += timedelta(seconds=seconds)
        await asyncio.sleep(0)


@pytest.fixture
def counting(db_session: AsyncSession) -> CountingSessions:
    return CountingSessions(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )


@pytest.fixture
async def running() -> AsyncIterator[Callable[[Worker, asyncio.Event], asyncio.Task[None]]]:
    tasks: list[asyncio.Task[None]] = []

    def start(worker: Worker, wakeup: asyncio.Event) -> asyncio.Task[None]:
        task = asyncio.create_task(worker.run_forever(wakeup))
        tasks.append(task)
        return task

    yield start
    for task in tasks:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


async def _waiting(wakeup: SpyEvent, times: int = 1) -> None:
    """Until the worker has started waiting on the event this many more times.

    It waits on it for good when idle, and alongside its sleep when something is due soon."""
    for _ in range(times):
        await asyncio.wait_for(wakeup.waits.get(), 5)


def _event() -> TourApprovedData:
    return TourApprovedData(
        tour_id=uuid4(),
        tour_title="Alps",
        provider=Recipient(user_id=uuid4(), email="p@example.com", name="Pat"),
    )


@dataclass
class FakeStep:
    name: str
    results: list[StepResult]
    calls: int = 0

    async def run(self, sessions: Sessions) -> StepResult:
        self.calls += 1
        return self.results.pop(0) if self.results else StepResult(0, None)


async def test_run_once_runs_every_step_once(counting: CountingSessions) -> None:
    a = FakeStep("a", [StepResult(3, None)])
    b = FakeStep("b", [StepResult(0, None)])
    assert await Worker(counting, [a, b]).run_once() == {"a": 3, "b": 0}
    assert (a.calls, b.calls) == (1, 1)


async def test_drain_repeats_until_nothing_was_done(counting: CountingSessions) -> None:
    a = FakeStep("a", [StepResult(2, None), StepResult(1, None), StepResult(0, None)])
    b = FakeStep("b", [StepResult(1, None)])
    assert await Worker(counting, [a, b]).drain(10) == {"a": 3, "b": 1}
    assert a.calls == 3


async def test_drain_stops_when_its_time_is_up(counting: CountingSessions) -> None:
    time = FakeTime()

    @dataclass
    class Slow:
        name: str = "slow"

        async def run(self, sessions: Sessions) -> StepResult:
            time.now += timedelta(seconds=4)
            return StepResult(1, None)

    assert await Worker(counting, [Slow()], clock=time.clock).drain(10) == {"slow": 3}


async def test_waiting_with_nothing_due_opens_no_session(
    counting: CountingSessions, running: Callable[[Worker, asyncio.Event], asyncio.Task[None]]
) -> None:
    time = FakeTime()
    worker = Worker(counting, [OutboxRelay(clock=time.clock)], clock=time.clock, sleep=time.sleep)
    wakeup = SpyEvent()

    running(worker, wakeup)
    await _waiting(wakeup)  # it drained once at startup, then started waiting
    opened = counting.opened
    assert opened >= 1

    for _ in range(20):
        await asyncio.sleep(0.01)
    assert counting.opened == opened
    assert time.slept == []

    wakeup.set()
    await _waiting(wakeup)
    assert counting.opened > opened


async def test_an_event_far_in_the_future_does_not_keep_it_awake(
    db_session: AsyncSession,
    counting: CountingSessions,
    running: Callable[[Worker, asyncio.Event], asyncio.Task[None]],
) -> None:
    time = FakeTime()
    await publish(db_session, _event(), actor_id=None)
    await db_session.execute(
        update(OutboxEvent).values(available_at=T0 + IDLE_HORIZON + timedelta(seconds=1))
    )
    await db_session.commit()
    worker = Worker(counting, [OutboxRelay(clock=time.clock)], clock=time.clock, sleep=time.sleep)
    wakeup = SpyEvent()

    running(worker, wakeup)
    await _waiting(wakeup)
    assert time.slept == []


async def test_an_event_due_in_five_minutes_is_run_after_sleeping_until_then(
    db_session: AsyncSession,
    counting: CountingSessions,
    running: Callable[[Worker, asyncio.Event], asyncio.Task[None]],
) -> None:
    time = FakeTime()
    event_id = await publish(db_session, _event(), actor_id=None)
    await db_session.execute(update(OutboxEvent).values(available_at=T0 + timedelta(minutes=5)))
    await db_session.commit()
    seen: list[Any] = []

    async def subscriber(session: AsyncSession, envelope: Envelope) -> None:
        seen.append((envelope.id, time.now))

    relay = OutboxRelay(clock=time.clock)
    relay.subscribe("TourApproved", subscriber)
    wakeup = SpyEvent()

    running(Worker(counting, [relay], clock=time.clock, sleep=time.sleep), wakeup)
    await _waiting(wakeup, times=2)  # while sleeping, then for good

    assert time.slept == [300.0]
    assert seen == [(event_id, T0 + timedelta(minutes=5))]
    row = (
        await db_session.scalars(select(OutboxEvent).execution_options(populate_existing=True))
    ).one()
    assert row.status is OutboxStatus.processed


async def test_a_wake_up_cuts_the_sleep_short(
    counting: CountingSessions, running: Callable[[Worker, asyncio.Event], asyncio.Task[None]]
) -> None:
    never = asyncio.Event()

    async def sleep_forever(seconds: float) -> None:
        await never.wait()

    step = FakeStep("a", [StepResult(0, T0 + timedelta(minutes=5))])
    worker = Worker(counting, [step], clock=lambda: T0, sleep=sleep_forever)
    wakeup = SpyEvent()

    running(worker, wakeup)
    await _waiting(wakeup)  # beside a sleep that never ends
    await asyncio.sleep(0.05)
    assert step.calls == 1

    wakeup.set()
    await _waiting(wakeup)  # ran again, then (next_due is None now) waits for a wake-up
    assert step.calls == 2


async def test_errors_pause_then_give_up_until_woken(
    counting: CountingSessions,
    running: Callable[[Worker, asyncio.Event], asyncio.Task[None]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    time = FakeTime()

    @dataclass
    class Broken:
        name: str = "broken"
        calls: int = 0

        async def run(self, sessions: Sessions) -> StepResult:
            self.calls += 1
            raise ConnectionError("database is waking up")

    step = Broken()
    wakeup = SpyEvent()
    told: list[int] = []

    async def tell() -> None:
        told.append(step.calls)

    worker = Worker(counting, [step], clock=time.clock, sleep=time.sleep, on_failing=tell)
    running(worker, wakeup)
    await _waiting(wakeup)

    assert step.calls == MAX_ERRORS_IN_A_ROW
    assert told == [MAX_ERRORS_IN_A_ROW]
    assert time.slept == [ERROR_PAUSE] * (MAX_ERRORS_IN_A_ROW - 1)
    assert "worker_failed" in capsys.readouterr().out

    wakeup.set()
    await _waiting(wakeup)
    assert step.calls == 2 * MAX_ERRORS_IN_A_ROW  # the count starts again after a wake-up


async def test_a_success_resets_the_error_count(
    counting: CountingSessions, running: Callable[[Worker, asyncio.Event], asyncio.Task[None]]
) -> None:
    time = FakeTime()
    outcomes = [False] * (MAX_ERRORS_IN_A_ROW - 1) + [True] + [False] * MAX_ERRORS_IN_A_ROW

    @dataclass
    class Flaky:
        name: str = "flaky"
        calls: int = 0

        async def run(self, sessions: Sessions) -> StepResult:
            self.calls += 1
            if not outcomes.pop(0):
                raise ConnectionError("down")
            return StepResult(0, time.now + timedelta(minutes=1))

    step = Flaky()
    wakeup = SpyEvent()

    running(Worker(counting, [step], clock=time.clock, sleep=time.sleep), wakeup)
    await _waiting(wakeup, times=2)  # while sleeping a minute, then for good
    assert step.calls == 2 * MAX_ERRORS_IN_A_ROW
    pauses = [ERROR_PAUSE] * (MAX_ERRORS_IN_A_ROW - 1)
    assert time.slept == [*pauses, 60.0, *pauses]


async def test_the_app_runs_the_worker_while_it_is_up(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    app: FastAPI = create_app(
        get_settings().model_copy(
            update={"notifications_worker": "inline", "booking_expiry_interval_seconds": 0}
        )
    )
    seen: list[Any] = []

    async def subscriber(session: AsyncSession, envelope: Envelope) -> None:
        seen.append(envelope.id)

    app.state.outbox_relay.subscribe("TourApproved", subscriber)
    before = asyncio.all_tasks()
    async with app.router.lifespan_context(app):
        async with app.state.sessionmaker() as s:
            event_id = await publish(s, _event(), actor_id=None)
            await s.commit()  # wakes the worker
        for _ in range(100):
            if seen:
                break
            await asyncio.sleep(0.05)
        assert seen == [event_id]
    assert not [t for t in asyncio.all_tasks() - before if not t.done()]


async def test_the_worker_can_be_turned_off() -> None:
    app: FastAPI = create_app(
        get_settings().model_copy(
            update={"notifications_worker": "off", "booking_expiry_interval_seconds": 0}
        )
    )
    before = asyncio.all_tasks()
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0.05)
        new = asyncio.all_tasks() - before
        assert not any("run_forever" in repr(t.get_coro()) for t in new)


def test_the_worker_module_imports() -> None:
    import app.worker as worker_module

    assert worker_module.POLL_SECONDS == 60
