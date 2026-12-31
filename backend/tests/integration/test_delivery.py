"""Sending emails: retries, dead-letter, failover, quota and leases (spec D§9).

Each test uses real connections that commit, as the worker does."""

import asyncio
import json
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.notifications import Category, Channel, Priority
from app.core.email import (
    EmailRefusedError,
    FailoverEmailSender,
    MailjetEmailSender,
    ProviderHealth,
)
from app.modules.notifications import delivery
from app.modules.notifications.delivery import LEASE, MAX_ATTEMPTS, DeliveryStep
from app.modules.notifications.models import (
    AttemptOutcome,
    DeliveryStatus,
    Notification,
    NotificationAttempt,
    NotificationDelivery,
)

Sessions = async_sessionmaker[AsyncSession]
ADDRESS = "mona@example.com"


class Clock:
    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now


async def _queue(sessions: Sessions, count: int = 1, clock: Clock | None = None) -> list[uuid.UUID]:
    ids = []
    async with sessions() as s:
        for i in range(count):
            n = Notification(
                recipient_id=f"r{i}",
                type="booking_accepted",
                category=Category.bookings,
                priority=Priority.high,
                data={},
                title="t",
                body="b",
                in_app=True,
                idempotency_key=f"test:{uuid.uuid4()}",
            )
            s.add(n)
            await s.flush()
            d = NotificationDelivery(
                notification_id=n.id,
                channel=Channel.email,
                address=f"{i}-{ADDRESS}",
                subject="Your booking request was accepted",
                body="Body with a secret code",
                status=DeliveryStatus.pending,
                priority=Priority.high,
                next_attempt_at=(clock or Clock())() - timedelta(seconds=1),
            )
            s.add(d)
            await s.flush()
            ids.append(d.id)
        await s.commit()
    return ids


async def _get(sessions: Sessions, delivery_id: uuid.UUID) -> NotificationDelivery:
    async with sessions() as s:
        return await s.get_one(NotificationDelivery, delivery_id)


async def _attempts(sessions: Sessions, delivery_id: uuid.UUID) -> list[NotificationAttempt]:
    async with sessions() as s:
        stmt = (
            select(NotificationAttempt)
            .where(NotificationAttempt.delivery_id == delivery_id)
            .order_by(NotificationAttempt.attempt, NotificationAttempt.started_at)
        )
        return list(await s.scalars(stmt))


def _mailjet(status: int, seen: list[dict[str, Any]], answer: Any = None) -> MailjetEmailSender:
    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(status, json=answer)

    return MailjetEmailSender("k", "s", "no-reply@x.com", "Tours", httpx.MockTransport(respond))


TAKEN = {"Messages": [{"Status": "success", "To": [{"MessageID": 576460}]}]}


def _step(*senders: tuple[str, Any], clock: Clock | None = None) -> DeliveryStep:
    clock = clock or Clock()
    health = ProviderHealth(clock)
    return DeliveryStep(FailoverEmailSender(list(senders), health, clock), clock=clock)


async def test_a_sent_email_is_recorded(sessions: Sessions) -> None:
    [delivery_id] = await _queue(sessions)
    seen: list[dict[str, Any]] = []
    step = _step(("mailjet", _mailjet(200, seen, TAKEN)))
    result = await step.run(sessions)
    assert result.done == 1 and result.next_due is None
    row = await _get(sessions, delivery_id)
    assert (row.status, row.provider, row.provider_message_id) == (
        DeliveryStatus.sent,
        "mailjet",
        "576460",
    )
    assert row.sent_at is not None and row.attempts == 1 and row.lease_until is None
    [message] = seen[0]["Messages"]
    assert message["CustomID"] == str(delivery_id)
    [attempt] = await _attempts(sessions, delivery_id)
    assert (attempt.attempt, attempt.provider, attempt.outcome) == (
        1,
        "mailjet",
        AttemptOutcome.sent,
    )
    assert (await step.run(sessions)).done == 0


class _Slow:
    """Says when an email is on its way, and answers when told to."""

    def __init__(self) -> None:
        self.on_its_way, self.answer = asyncio.Event(), asyncio.Event()
        self.sent = 0

    async def send(self, *_: Any, **__: Any) -> str:
        self.sent += 1
        self.on_its_way.set()
        await self.answer.wait()
        return "id"


async def test_a_stop_waits_for_the_email_on_its_way(sessions: Sessions) -> None:
    """A deploy stops the old version at any moment. What was sent is recorded, so that the new
    version doesn't send it again, and no further one is begun."""
    first, second = await _queue(sessions, 2)
    slow = _Slow()
    step = _step(("slow", slow))
    running = asyncio.create_task(step.run(sessions))
    await slow.on_its_way.wait()
    running.cancel()
    await asyncio.wait({running}, timeout=5)
    assert running.cancelled()
    finishing = asyncio.create_task(step.finish())
    await asyncio.sleep(0.05)
    assert not finishing.done()
    slow.answer.set()
    await asyncio.wait_for(finishing, 5)
    rows = [await _get(sessions, id_) for id_ in (first, second)]
    assert slow.sent == 1
    # The other one is free at once: the new version doesn't wait for the lease to end.
    assert {(r.status, r.attempts) for r in rows} == {
        (DeliveryStatus.sent, 1),
        (DeliveryStatus.pending, 0),
    }


@pytest.mark.parametrize("moment", ["_claim", "_renew"])
async def test_a_stop_before_the_first_email_gives_all_back(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    """The database has saved the claim, and the worker is stopped before it hears that."""
    ids = await _queue(sessions, 2)
    seen: list[dict[str, Any]] = []
    step = _step(("mailjet", _mailjet(200, seen)))
    saved, go_on = asyncio.Event(), asyncio.Event()
    real = getattr(step, moment)

    async def slowly(*args: Any) -> Any:
        result = await real(*args)
        saved.set()
        await go_on.wait()
        return result

    monkeypatch.setattr(step, moment, slowly)
    running = asyncio.create_task(step.run(sessions))
    await saved.wait()
    running.cancel()
    await asyncio.wait({running}, timeout=5)
    assert running.cancelled()
    go_on.set()
    await asyncio.wait_for(step.finish(), 5)
    rows = [await _get(sessions, id_) for id_ in ids]
    assert [(r.status, r.attempts, r.lease_until) for r in rows] == [
        (DeliveryStatus.pending, 0, None)
    ] * 2
    monkeypatch.undo()
    assert (await step.run(sessions)).done == 2
    assert len(seen) == 2


async def test_only_its_own_emails_are_given_back(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It was away for longer than its lease, and another worker is sending the email."""
    clock = Clock()
    [delivery_id] = await _queue(sessions, clock=clock)
    step, other = (_step(("mailjet", _mailjet(200, [])), clock=clock) for _ in range(2))
    away = asyncio.Event()

    async def never(*args: Any) -> bool:
        away.set()
        await asyncio.Event().wait()
        return True

    monkeypatch.setattr(step, "_renew", never)
    running = asyncio.create_task(step.run(sessions))
    await away.wait()
    clock.now += delivery.LEASE + timedelta(seconds=1)
    assert len(await other._claim(sessions)) == 1
    running.cancel()
    await asyncio.wait({running}, timeout=5)
    await asyncio.wait_for(step.finish(), 5)
    row = await _get(sessions, delivery_id)
    assert (row.status, row.attempts) == (DeliveryStatus.sending, 2)


async def test_a_stop_doesnt_wait_forever(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The host would kill the server. The email comes again after its lease."""
    monkeypatch.setattr(delivery, "FINISH_SECONDS", 0.05)
    [delivery_id] = await _queue(sessions)
    slow = _Slow()
    step = _step(("slow", slow))
    running = asyncio.create_task(step.run(sessions))
    await slow.on_its_way.wait()
    running.cancel()
    await asyncio.wait({running}, timeout=5)
    await asyncio.wait_for(step.finish(), 5)
    await step.finish()  # nothing left
    assert (await _get(sessions, delivery_id)).status is DeliveryStatus.sending


async def test_failures_retry_and_go_dead_after_the_last_attempt(sessions: Sessions) -> None:
    clock = Clock()
    [delivery_id] = await _queue(sessions, clock=clock)
    seen: list[dict[str, Any]] = []
    step = _step(("mailjet", _mailjet(503, seen)), clock=clock)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        assert (await step.run(sessions)).done == 1
        row = await _get(sessions, delivery_id)
        assert row.attempts == attempt
        if attempt < MAX_ATTEMPTS:
            assert row.status is DeliveryStatus.failed
            assert (await step.run(sessions)).done == 0  # not due yet
            clock.now = row.next_attempt_at + timedelta(seconds=1)
    assert row.status is DeliveryStatus.dead and row.last_error_code == "http_503"
    attempts = await _attempts(sessions, delivery_id)
    assert [a.attempt for a in attempts] == list(range(1, MAX_ATTEMPTS + 1))
    assert {a.outcome for a in attempts} == {AttemptOutcome.transient}
    clock.now += timedelta(days=1)
    assert (await step.run(sessions)).done == 0  # dead stays dead


async def test_a_permanent_failure_is_dead_at_once(sessions: Sessions) -> None:
    [delivery_id] = await _queue(sessions)
    step = _step(("mailjet", _mailjet(400, [], {"ErrorCode": "send-0008"})))
    await step.run(sessions)
    row = await _get(sessions, delivery_id)
    assert (row.status, row.attempts, row.last_error_code) == (DeliveryStatus.dead, 1, "send-0008")


class Fake:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.sent: list[str] = []

    async def send(self, to: str, subject: str, body: str) -> None:
        await asyncio.sleep(0)
        if self.error is not None:
            raise self.error
        self.sent.append(to)


async def test_gmail_full_goes_through_mailjet(sessions: Sessions) -> None:
    [delivery_id] = await _queue(sessions)
    mailjet = Fake()
    step = _step(
        ("gmail_script", Fake(EmailRefusedError(200, "daily_limit"))), ("mailjet", mailjet)
    )
    await step.run(sessions)
    row = await _get(sessions, delivery_id)
    assert (row.status, row.provider) == (DeliveryStatus.sent, "mailjet")
    outcomes = [(a.provider, a.outcome) for a in await _attempts(sessions, delivery_id)]
    assert outcomes == [("gmail_script", AttemptOutcome.quota), ("mailjet", AttemptOutcome.sent)]


async def test_every_provider_full_waits_for_midnight_without_spending_attempts(
    sessions: Sessions,
) -> None:
    clock = Clock()
    ids = await _queue(sessions, 2, clock=clock)
    full = EmailRefusedError(200, "daily_limit")
    step = _step(
        ("gmail_script", Fake(full)), ("mailjet", Fake(EmailRefusedError(429, None))), clock=clock
    )
    assert (await step.run(sessions)).done == 2
    midnight = datetime.combine(clock.now.date() + timedelta(days=1), datetime.min.time(), UTC)
    for delivery_id in ids:
        row = await _get(sessions, delivery_id)
        assert (row.status, row.attempts) == (DeliveryStatus.pending, 0)
        assert midnight <= row.next_attempt_at <= midnight + timedelta(minutes=10)
    assert (await step.run(sessions)).done == 0


async def test_an_expired_lease_is_taken_over_and_sent_once(sessions: Sessions) -> None:
    clock = Clock()
    [delivery_id] = await _queue(sessions, clock=clock)
    async with sessions() as s:  # a worker claimed it and died
        await s.execute(
            update(NotificationDelivery)
            .where(NotificationDelivery.id == delivery_id)
            .values(status=DeliveryStatus.sending, attempts=1, lease_until=clock.now + LEASE)
        )
        await s.commit()
    fake = Fake()
    step = _step(("fake", fake), clock=clock)
    assert (await step.run(sessions)).done == 0  # still leased
    clock.now += LEASE + timedelta(seconds=1)
    assert (await step.run(sessions)).done == 1
    assert (await step.run(sessions)).done == 0
    assert fake.sent == [f"0-{ADDRESS}"]
    row = await _get(sessions, delivery_id)
    assert (row.status, row.attempts) == (DeliveryStatus.sent, 2)


async def test_a_stale_worker_cannot_overwrite_the_new_result(sessions: Sessions) -> None:
    clock = Clock()
    [delivery_id] = await _queue(sessions, clock=clock)
    sending, release = asyncio.Event(), asyncio.Event()

    class Stuck:
        async def send(self, to: str, subject: str, body: str) -> None:
            sending.set()
            await release.wait()
            raise EmailRefusedError(500, None)

    stale = _step(("stuck", Stuck()), clock=clock)
    first = asyncio.create_task(stale.run(sessions))
    # Not when the row says `sending`: the worker renews its lease once more after that, and would
    # take the later time below for it.
    async with asyncio.timeout(10):
        await sending.wait()
    clock.now += LEASE + timedelta(seconds=1)  # its lease runs out; another worker sends it
    await _step(("fake", Fake()), clock=clock).run(sessions)
    release.set()
    await first
    row = await _get(sessions, delivery_id)
    assert (row.status, row.attempts) == (DeliveryStatus.sent, 2)
    assert [a.provider for a in await _attempts(sessions, delivery_id)] == ["fake"]


async def test_two_workers_send_each_email_once(sessions: Sessions) -> None:
    ids = await _queue(sessions, 30)
    fake = Fake()
    steps = [_step(("fake", fake)) for _ in range(2)]

    async def work(step: DeliveryStep) -> int:
        total = 0
        while (done := (await step.run(sessions)).done) > 0:
            total += done
        return total

    totals = await asyncio.gather(*(work(s) for s in steps))
    assert sum(totals) == 30
    assert sorted(Counter(fake.sent).values()) == [1] * 30
    for delivery_id in ids:
        assert (await _get(sessions, delivery_id)).status is DeliveryStatus.sent


async def test_sending_holds_no_database_connection(sessions: Sessions, engine: Any) -> None:
    await _queue(sessions)
    held: list[int] = []

    class Watching:
        async def send(self, to: str, subject: str, body: str) -> None:
            held.append(engine.sync_engine.pool.checkedout())

    await _step(("watching", Watching())).run(sessions)
    assert held == [0]


async def test_attempts_hold_no_address_or_body(sessions: Sessions) -> None:
    [delivery_id] = await _queue(sessions)
    await _step(("mailjet", _mailjet(503, []))).run(sessions)
    [attempt] = await _attempts(sessions, delivery_id)
    values = str({c.name: getattr(attempt, c.name) for c in NotificationAttempt.__table__.columns})
    assert ADDRESS not in values and "secret code" not in values


async def test_a_slow_provider_does_not_make_a_second_worker_send_too(sessions: Sessions) -> None:
    """20 emails at 7 seconds take longer than one lease."""
    clock = Clock()
    await _queue(sessions, 20, clock=clock)
    others = Fake()
    second = _step(("fake", others), clock=clock)
    sent: list[str] = []

    class Slow:
        async def send(self, to: str, subject: str, body: str) -> None:
            clock.now += timedelta(seconds=7)
            sent.append(to)
            await second.run(sessions)

    assert (await _step(("slow", Slow()), clock=clock).run(sessions)).done == 20
    assert len(set(sent)) == len(sent) == 20
    assert others.sent == []


async def test_what_another_worker_took_over_is_not_sent_again(sessions: Sessions) -> None:
    clock = Clock()
    await _queue(sessions, 3, clock=clock)
    others = Fake()
    sent: list[str] = []

    class Paused:
        async def send(self, to: str, subject: str, body: str) -> None:
            sent.append(to)
            clock.now += LEASE + timedelta(seconds=1)  # the server slept in the middle
            await _step(("fake", others), clock=clock).run(sessions)

    await _step(("paused", Paused()), clock=clock).run(sessions)
    assert len(sent) == 1  # that one was already on its way
    assert len(others.sent) == 3
