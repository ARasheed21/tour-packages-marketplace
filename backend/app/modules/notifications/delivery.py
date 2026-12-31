"""The delivery step: claim due emails, send them, record what happened (spec D§9.1, D§9.2).

Claiming and recording are two short transactions; the send between them holds no database
connection. A claimed delivery is `sending` with a lease: no other worker takes it until the
lease ends, and a result is only saved while the row is still the one this worker claimed. The
lease is renewed before each email, so a slow provider doesn't make another worker send the rest.
"""

import asyncio
import random
import uuid
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import and_, func, insert, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.notifications import Channel
from app.core.clock import utc_now
from app.core.email import FailoverEmailSender, Outcome, ProviderHealth, ProviderTry, next_midnight
from app.core.logging import mask_email
from app.core.metrics import Metrics
from app.core.worker import Sessions, Step, StepResult, backoff_delay
from app.modules.notifications.channels.email import EmailChannel
from app.modules.notifications.models import (
    AttemptOutcome,
    DeliveryStatus,
    NotificationAttempt,
    NotificationDelivery,
)

log = structlog.get_logger()

MAX_ATTEMPTS = 6
LEASE = timedelta(minutes=2)
# How long an email that is on its way may still take when the server stops. The host waits 30
# seconds, and open requests come first, for at most 20.
FINISH_SECONDS = 8.0
BATCH_SIZE = 20
QUOTA_JITTER = timedelta(minutes=10)

D = NotificationDelivery
_RETRYABLE = (DeliveryStatus.pending, DeliveryStatus.failed)
_UNSENT = (*_RETRYABLE, DeliveryStatus.sending, DeliveryStatus.dead)


@dataclass(frozen=True)
class _Claimed:
    id: uuid.UUID
    address: str | None
    subject: str | None
    body: str | None
    attempts: int


def next_state(
    attempts: int,
    tries: list[ProviderTry],
    now: datetime,
    health: ProviderHealth,
    rng: Callable[[], float] = random.random,
) -> tuple[DeliveryStatus, datetime | None, int]:
    """(status, next_attempt_at, attempts to store) after attempt number `attempts`."""
    outcomes = [t.outcome for t in tries]
    if Outcome.sent in outcomes:
        return DeliveryStatus.sent, None, attempts
    if outcomes and outcomes[-1] is Outcome.permanent:
        return DeliveryStatus.dead, None, attempts
    if not tries:
        # Every provider is left out for now (breaker or quota): not this email's fault.
        when = health.next_available_at() or now + backoff_delay(1, rng)
        return DeliveryStatus.pending, when, attempts - 1
    if all(o is Outcome.quota for o in outcomes):
        # A full quota is not the email's fault either: try after midnight, attempt given back.
        return DeliveryStatus.pending, next_midnight(now) + QUOTA_JITTER * rng(), attempts - 1
    if attempts >= MAX_ATTEMPTS:
        return DeliveryStatus.dead, None, attempts
    return DeliveryStatus.failed, now + backoff_delay(attempts, rng), attempts


class DeliveryStep(Step):
    name = "deliveries"

    def __init__(
        self,
        sender: FailoverEmailSender,
        *,
        metrics: Metrics | None = None,
        on_dead: Callable[[int], Awaitable[None]] | None = None,
        batch_size: int = BATCH_SIZE,
        clock: Callable[[], datetime] = utc_now,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self.sender = sender  # public: tests swap in a fake
        self._metrics = metrics
        self._on_dead = on_dead  # told how many, after each batch
        self._batch_size = batch_size
        self._clock = clock
        self._rng = rng
        self._on_its_way: set[asyncio.Task[Any]] = set()

    def _go_on[T](self, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        """Its own task, so that it goes on when `run` is cancelled: `finish` waits for it."""
        task = asyncio.create_task(work)
        self._on_its_way.add(task)
        task.add_done_callback(self._on_its_way.discard)
        return task

    async def finish(self) -> None:
        """When the server stops, before the database goes: an email that was sent while nobody
        saved that would be sent again by the next version, and one that is still claimed would
        wait until its lease ends."""
        if not self._on_its_way:
            return
        _, late = await asyncio.wait(self._on_its_way, timeout=FINISH_SECONDS)
        for task in late:
            task.cancel()
        await asyncio.gather(*late, return_exceptions=True)

    async def run(self, sessions: Sessions) -> StepResult:
        claiming = self._go_on(self._claim(sessions))
        begun: set[uuid.UUID] = set()
        try:
            claimed = await asyncio.shield(claiming)
            dead = await self._send_all(sessions, claimed, begun)
        except BaseException:  # also when it is cancelled, as by a deploy
            self._go_on(self._give_back(sessions, claiming, begun))
            raise
        if dead and self._on_dead is not None:
            await self._on_dead(dead)
        async with sessions() as session, session.begin():
            next_due = await _next_due(session)
        return StepResult(done=len(claimed), next_due=next_due)

    async def _send_all(
        self, sessions: Sessions, claimed: list[_Claimed], begun: set[uuid.UUID]
    ) -> int:
        """How many are dead now. `begun` gets the ones that may have been sent."""
        channel = EmailChannel(self.sender)
        dead = 0
        for position, delivery in enumerate(claimed):
            if not await self._renew(sessions, claimed[position:]):
                log.warning("delivery_taken_over", delivery_id=str(delivery.id))
                continue
            begun.add(delivery.id)
            one = self._go_on(self._send_and_record(sessions, channel, delivery))
            dead += await asyncio.shield(one) is DeliveryStatus.dead
        return dead

    async def _give_back(
        self,
        sessions: Sessions,
        claiming: asyncio.Task[list[_Claimed]],
        begun: set[uuid.UUID],
    ) -> None:
        """Those that nobody began to send are free at once, for the next version or the next run.
        If this fails, their lease ends by itself."""
        try:
            left = [(c.id, c.attempts) for c in await claiming if c.id not in begun]
            if not left:
                return
            async with sessions() as session, session.begin():
                await session.execute(
                    update(D)
                    .where(
                        # Another worker that took one over has moved its attempts on.
                        tuple_(D.id, D.attempts).in_(left),
                        D.status == DeliveryStatus.sending,
                    )
                    .values(
                        status=DeliveryStatus.pending,
                        attempts=D.attempts - 1,
                        lease_until=None,
                        updated_at=func.now(),
                    )
                )
        except Exception as exc:
            log.warning("deliveries_not_given_back", error=type(exc).__name__)

    async def _claim(self, sessions: Sessions) -> list[_Claimed]:
        now = self._clock()
        async with sessions() as session, session.begin():
            due = (
                select(D.id)
                .where(
                    D.channel == Channel.email,
                    or_(
                        and_(D.status.in_(_RETRYABLE), D.next_attempt_at <= now),
                        and_(D.status == DeliveryStatus.sending, D.lease_until < now),
                    ),
                )
                .order_by(D.priority, D.next_attempt_at, D.id)
                .limit(self._batch_size)
                .with_for_update(skip_locked=True)
            )
            ids = list((await session.execute(due)).scalars())
            if not ids:
                return []
            rows = await session.execute(
                update(D)
                .where(D.id.in_(ids))
                .values(
                    status=DeliveryStatus.sending,
                    attempts=D.attempts + 1,
                    lease_until=now + LEASE,
                    updated_at=func.now(),
                )
                .returning(D.id, D.address, D.subject, D.body, D.attempts)
            )
            claimed = {r.id: _Claimed(r.id, r.address, r.subject, r.body, r.attempts) for r in rows}
        return [claimed[i] for i in ids]  # in the claim order

    async def _renew(self, sessions: Sessions, waiting: list[_Claimed]) -> bool:
        """A new lease for all that this worker still has to send. Whether the first is still
        its own: another worker may have it after a long pause, such as a sleeping server."""
        async with sessions() as session, session.begin():
            kept = await session.execute(
                update(D)
                .where(
                    tuple_(D.id, D.attempts).in_([(w.id, w.attempts) for w in waiting]),
                    D.status == DeliveryStatus.sending,
                )
                .values(lease_until=self._clock() + LEASE)
                .returning(D.id)
            )
            return waiting[0].id in set(kept.scalars())

    async def _send_and_record(
        self, sessions: Sessions, channel: EmailChannel, delivery: _Claimed
    ) -> DeliveryStatus | None:
        return await self._record(sessions, delivery, await self._send(channel, delivery))

    async def _send(self, channel: EmailChannel, delivery: _Claimed) -> list[ProviderTry]:
        if not (delivery.address and delivery.subject and delivery.body is not None):
            now = self._clock()  # nothing to send with: retrying will not help
            return [ProviderTry("none", Outcome.permanent, "incomplete", now, now)]
        return await channel.deliver(delivery.id, delivery.address, delivery.subject, delivery.body)

    async def _record(
        self, sessions: Sessions, delivery: _Claimed, tries: list[ProviderTry]
    ) -> DeliveryStatus | None:
        """The status saved, or None when another worker has taken over."""
        now = self._clock()
        status, next_at, attempts = next_state(
            delivery.attempts, tries, now, self.sender.health, self._rng
        )
        sent = next((t for t in tries if t.outcome is Outcome.sent), None)
        last = tries[-1] if tries else None
        values: dict[str, object] = {
            "status": status,
            "attempts": attempts,
            "lease_until": None,
            "updated_at": func.now(),
            "provider": last.provider if last else None,
            "last_error_code": None if sent else (last.error_code if last else "no_provider"),
        }
        if next_at is not None:
            values["next_attempt_at"] = next_at
        if sent is not None:
            values |= {"sent_at": sent.finished_at, "provider_message_id": sent.message_id}
        async with sessions() as session, session.begin():
            # Only while this worker still holds it: a worker that comes back after its lease
            # ended finds the row claimed again (attempts moved on) and changes nothing.
            result = await session.execute(
                update(D)
                .where(
                    D.id == delivery.id,
                    D.status == DeliveryStatus.sending,
                    D.attempts == delivery.attempts,
                )
                .values(values)
            )
            if result.rowcount != 1:  # type: ignore[attr-defined]
                log.warning("delivery_result_stale", delivery_id=str(delivery.id))
                return None
            if tries:
                await session.execute(
                    insert(NotificationAttempt),
                    [
                        {
                            "delivery_id": delivery.id,
                            "attempt": delivery.attempts,
                            "provider": t.provider,
                            "started_at": t.started_at,
                            "finished_at": t.finished_at,
                            "outcome": AttemptOutcome(t.outcome.value),
                            "error_code": t.error_code,
                        }
                        for t in tries
                    ],
                )
        self._report(delivery, tries, status)
        return status

    def _report(self, delivery: _Claimed, tries: list[ProviderTry], status: DeliveryStatus) -> None:
        for t in tries:
            if self._metrics is not None:
                self._metrics.delivery(Channel.email.value, t.provider, t.outcome.value)
        fields = {
            "delivery_id": str(delivery.id),
            "attempt": delivery.attempts,
            "to": mask_email(delivery.address or ""),
            "provider": tries[-1].provider if tries else None,
            "code": tries[-1].error_code if tries else None,
        }
        if status is DeliveryStatus.sent:
            log.info("delivery_sent", **fields)
        elif status is DeliveryStatus.dead:
            log.error("delivery_dead", **fields)
        else:
            log.warning("delivery_failed", status=status.value, **fields)


async def queue_depth(session: AsyncSession) -> dict[str, int]:
    """How many emails are not sent, for each such status."""
    rows = await session.execute(
        select(D.status, func.count())
        .where(D.channel == Channel.email, D.status.in_(_UNSENT))
        .group_by(D.status)
    )
    return {s.value: 0 for s in _UNSENT} | {status.value: count for status, count in rows}


async def _next_due(session: AsyncSession) -> datetime | None:
    retry = await session.scalar(
        select(func.min(D.next_attempt_at)).where(
            D.channel == Channel.email, D.status.in_(_RETRYABLE)
        )
    )
    lease = await session.scalar(
        select(func.min(D.lease_until)).where(D.status == DeliveryStatus.sending)
    )
    dues = [d for d in (retry, lease) if d is not None]
    return min(dues, default=None)
