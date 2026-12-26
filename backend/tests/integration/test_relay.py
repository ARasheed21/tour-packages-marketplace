"""The outbox relay hands each event to its subscribers exactly once (spec D§7.4)."""

import asyncio
from collections import Counter
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.events import Envelope, Recipient, TourApprovedData
from app.core.clock import utc_now
from app.core.outbox import (
    MAX_EVENT_ATTEMPTS,
    OutboxEvent,
    OutboxRelay,
    OutboxStatus,
    Subscriber,
    publish,
)
from app.core.worker import Worker
from tests.conftest import Drain

EMAIL = "secret-person@example.com"


def _tour_approved() -> TourApprovedData:
    return TourApprovedData(
        tour_id=uuid4(),
        tour_title="Alps",
        provider=Recipient(user_id=uuid4(), email=EMAIL, name="Pat"),
    )


async def _publish(session: AsyncSession, count: int = 1) -> list[UUID]:
    ids = []
    for _ in range(count):
        event_id = await publish(session, _tour_approved(), actor_id=None)
        assert event_id is not None
        ids.append(event_id)
    await session.commit()
    return ids


async def _row(session: AsyncSession, event_id: UUID) -> OutboxEvent:
    stmt = select(OutboxEvent).where(OutboxEvent.id == event_id)
    return (await session.scalars(stmt.execution_options(populate_existing=True))).one()


def _relay(app: FastAPI) -> OutboxRelay:
    relay: OutboxRelay = app.state.outbox_relay
    return relay


async def test_the_app_logs_every_event_it_relays(
    app: FastAPI, db_session: AsyncSession, drain: Drain
) -> None:
    [event_id] = await _publish(db_session)

    # The notification service hears every event its rules name, and so does the search index.
    assert len(_relay(app).subscribers("TourApproved")) == 2
    assert (await drain())["outbox"] == 1

    row = await _row(db_session, event_id)
    assert row.status is OutboxStatus.processed
    assert row.processed_at is not None
    assert (await drain())["outbox"] == 0


async def test_an_event_is_processed_after_its_subscribers_ran(
    app: FastAPI, db_session: AsyncSession, drain: Drain
) -> None:
    seen: list[tuple[UUID, str]] = []

    async def subscriber(session: AsyncSession, envelope: Envelope) -> None:
        # Runs in the relay's transaction: it sees the event, still pending.
        row = (await session.scalars(select(OutboxEvent))).one()
        assert row.status is OutboxStatus.pending
        seen.append((envelope.id, envelope.type))

    _relay(app).subscribe("TourApproved", subscriber)
    [event_id] = await _publish(db_session)

    await drain()

    assert seen == [(event_id, "TourApproved")]
    assert (await _row(db_session, event_id)).status is OutboxStatus.processed


async def test_a_failing_subscriber_backs_off_without_blocking_the_others(
    app: FastAPI, db_session: AsyncSession, drain: Drain
) -> None:
    bad, *good = await _publish(db_session, 3)
    written: list[UUID] = []

    async def subscriber(session: AsyncSession, envelope: Envelope) -> None:
        # Its own writes are rolled back with it when it fails.
        session.add(
            OutboxEvent(
                id=uuid4(),
                type="Side",
                version=1,
                payload={},
                dedupe_key=str(envelope.id),
                status=OutboxStatus.processed,
            )
        )
        await session.flush()
        if envelope.id == bad:
            raise ValueError(f"cannot handle {envelope.data['provider']['email']}")
        written.append(envelope.id)

    _relay(app).subscribe("TourApproved", subscriber)
    before = utc_now()
    assert (await drain())["outbox"] == 3
    after = utc_now()

    failed = await _row(db_session, bad)
    assert failed.status is OutboxStatus.pending
    assert failed.attempts == 1
    assert before + timedelta(seconds=48) <= failed.available_at <= after + timedelta(seconds=72)
    assert failed.last_error == "ValueError"  # the class only: the message named an email
    for event_id in good:
        assert (await _row(db_session, event_id)).status is OutboxStatus.processed
    assert sorted(written) == sorted(good)
    sides = (
        await db_session.scalars(select(OutboxEvent.dedupe_key).where(OutboxEvent.type == "Side"))
    ).all()
    assert sorted(sides) == sorted(str(i) for i in good)


async def test_after_five_failures_the_event_is_dead(
    app: FastAPI,
    db_session: AsyncSession,
    drain: Drain,
    capsys: pytest.CaptureFixture[str],
    outbox: list[tuple[str, str, str]],
) -> None:
    app.state.error_alerts.to = "owner@example.com"
    [event_id] = await _publish(db_session)

    async def subscriber(session: AsyncSession, envelope: Envelope) -> None:
        raise RuntimeError("template missing")

    _relay(app).subscribe("TourApproved", subscriber)
    for attempt in range(1, MAX_EVENT_ATTEMPTS + 1):
        await db_session.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == event_id)
            .values(available_at=utc_now() - timedelta(seconds=1))
        )
        assert (await drain())["outbox"] == 1
        row = await _row(db_session, event_id)
        assert row.attempts == attempt
        expected = OutboxStatus.dead if attempt == MAX_EVENT_ATTEMPTS else OutboxStatus.pending
        assert row.status is expected
        assert len(outbox) == (attempt == MAX_EVENT_ATTEMPTS)  # a person hears of it

    assert "TourApproved" in outbox[0][2]
    assert row.last_error == "RuntimeError"
    assert (await drain())["outbox"] == 0  # a dead event is never tried again
    out = capsys.readouterr().out
    assert "event_dead" in out and str(event_id) in out
    assert EMAIL not in out


async def test_the_error_kept_is_short_and_has_no_payload(
    app: FastAPI, db_session: AsyncSession, drain: Drain
) -> None:
    [event_id] = await _publish(db_session)

    async def subscriber(session: AsyncSession, envelope: Envelope) -> None:
        raise KeyError(f"{EMAIL} " + "x" * 5000)

    _relay(app).subscribe("TourApproved", subscriber)
    await drain()

    row = await _row(db_session, event_id)
    assert row.last_error == "KeyError"
    assert EMAIL not in row.last_error and "x" * 10 not in row.last_error


async def test_a_database_error_keeps_the_driver_class_and_sqlstate_but_not_the_detail(
    app: FastAPI, db_session: AsyncSession, drain: Drain
) -> None:
    [event_id] = await _publish(db_session)

    async def subscriber(session: AsyncSession, envelope: Envelope) -> None:
        # The driver's DETAIL line shows the key's value: here, an email.
        for _ in range(2):
            session.add(
                OutboxEvent(id=uuid4(), type="Side", version=1, payload={}, dedupe_key=EMAIL)
            )
            await session.flush()

    _relay(app).subscribe("TourApproved", subscriber)
    await drain()

    row = await _row(db_session, event_id)
    assert row.last_error is not None
    assert row.last_error.startswith("IntegrityError: ")
    assert "UniqueViolation" in row.last_error and "sqlstate 23505" in row.last_error
    assert EMAIL not in row.last_error


async def test_next_due_is_the_earliest_waiting_event(db_session: AsyncSession) -> None:
    sessions = async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    relay = OutboxRelay()
    assert (await relay.run(sessions)).next_due is None

    first, second = await _publish(db_session, 2)
    soon = utc_now() + timedelta(minutes=5)
    later = soon + timedelta(minutes=5)
    for event_id, when in ((first, later), (second, soon)):
        await db_session.execute(
            update(OutboxEvent).where(OutboxEvent.id == event_id).values(available_at=when)
        )

    result = await relay.run(sessions)
    assert (result.done, result.next_due) == (0, soon)


async def test_two_relays_at_once_call_each_subscriber_exactly_once(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as s:
        ids = await _publish(s, 40)
    calls: Counter[UUID] = Counter()
    started: set[int] = set()
    both_started = asyncio.Event()

    def subscriber_of(number: int) -> Subscriber:
        async def subscriber(session: AsyncSession, envelope: Envelope) -> None:
            calls[envelope.id] += 1
            # Each relay holds its claimed rows until the other has claimed some too, so the
            # second one must have skipped the locked ones. The timeout only guards the test.
            started.add(number)
            if len(started) == 2:
                both_started.set()
            await asyncio.wait_for(both_started.wait(), timeout=10)

        return subscriber

    workers = []
    for number in range(2):
        relay = OutboxRelay(batch_size=5)
        relay.subscribe("TourApproved", subscriber_of(number))
        workers.append(Worker(sessions, [relay]))

    done = await asyncio.gather(*(w.drain(30) for w in workers))

    assert all(d["outbox"] > 0 for d in done)
    assert sum(d["outbox"] for d in done) == 40
    assert calls == Counter({event_id: 1 for event_id in ids})
    async with sessions() as s:
        statuses = (await s.scalars(select(OutboxEvent.status))).all()
    assert statuses == [OutboxStatus.processed] * 40
