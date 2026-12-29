"""Transactional outbox (spec D§7.3, D§7.4, D§9.5): publish(), the wake-up hook and the relay.

An event is inserted in the same transaction as the change that caused it, so it exists
if and only if that change was committed. The relay, a worker step, hands it to its
subscribers.
"""

import asyncio
import random
import uuid
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from enum import StrEnum
from typing import Any

import structlog
from pydantic import BaseModel
from sqlalchemy import Enum, Index, Text, event, func, select, text, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, Session, SessionTransaction, mapped_column
from uuid6 import uuid7

from app.contracts.events import EVENT_TYPES, Envelope
from app.core.clock import utc_now
from app.core.db import Base
from app.core.metrics import Metrics
from app.core.worker import Sessions, Step, StepResult, backoff_delay
from app.gateway import request_id_ctx
from app.gateway.tracing import current_traceparent, link_to, span

log = structlog.get_logger()

MAX_EVENT_ATTEMPTS = 5
BATCH_SIZE = 50
_MAX_ERROR_LENGTH = 500


class OutboxStatus(StrEnum):
    pending = "pending"
    processed = "processed"
    dead = "dead"


class OutboxEvent(Base):
    __tablename__ = "event_outbox"
    __table_args__ = (
        Index(
            "ix_event_outbox_pending",
            "available_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)  # = the envelope id
    type: Mapped[str] = mapped_column(Text)
    version: Mapped[int]
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)  # the whole envelope
    dedupe_key: Mapped[str | None] = mapped_column(Text, unique=True)
    status: Mapped[OutboxStatus] = mapped_column(
        Enum(OutboxStatus, name="outbox_status", values_callable=lambda e: [m.value for m in e]),
        default=OutboxStatus.pending,
        server_default=OutboxStatus.pending.value,
    )
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    available_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_error: Mapped[str | None] = mapped_column(
        Text
    )  # exception class names only, never a message
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    processed_at: Mapped[datetime | None]


_EVENT_NAMES = {model: name for name, model in EVENT_TYPES.items()}


async def publish(
    session: AsyncSession,
    data: BaseModel,
    *,
    actor_id: uuid.UUID | None,
    dedupe_key: str | None = None,
) -> uuid.UUID | None:
    """Queue an event in the caller's transaction. Does not commit.

    Returns the event id, or None when an event with this dedupe_key already exists.
    """
    name = _EVENT_NAMES.get(type(data))
    if name is None:
        raise ValueError(f"{type(data).__name__} is not a registered event")
    envelope = Envelope(
        id=uuid7(),
        type=name,
        occurred_at=utc_now(),
        actor_id=actor_id,
        correlation_id=request_id_ctx.get(),
        dedupe_key=dedupe_key,
        trace_parent=current_traceparent(),
        data=data.model_dump(mode="json"),
    )
    stmt = (
        pg_insert(OutboxEvent)
        .values(
            id=envelope.id,
            type=envelope.type,
            version=envelope.version,
            payload=envelope.model_dump(mode="json"),
            dedupe_key=dedupe_key,
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
        .returning(OutboxEvent.id)
    )
    event_id = (await session.execute(stmt)).scalar_one_or_none()
    if event_id is not None:
        session.info["published"] = True
    return event_id


# --- wake-up -----------------------------------------------------------------------------
# One listener on the Session class for the whole process, registered once. It sets the
# event of the most recent install_wakeup() call: the process has one running app, and
# tests (one create_app each) only ever care about the app they just built.
_wakeup_target: asyncio.Event | None = None
_on_published: Callable[[datetime], None] | None = None
_listening = False


def _after_commit(session: Session) -> None:
    # SQLAlchemy also dispatches after_commit when a savepoint is released. Only the commit
    # of the outermost transaction makes the event visible to the worker.
    if session.in_nested_transaction():
        return
    if session.info.pop("published", False):
        if _on_published is not None:
            _on_published(utc_now())
        if _wakeup_target is not None:
            _wakeup_target.set()


def _after_transaction_end(session: Session, transaction: SessionTransaction) -> None:
    # The outermost transaction ended (after a commit the flag is already gone): a rollback or
    # close discards its events, so nobody should be woken for them. Savepoints keep the flag.
    if transaction.parent is None:
        session.info.pop("published", None)


def install_wakeup(
    wakeup: asyncio.Event, on_published: Callable[[datetime], None] | None = None
) -> None:
    """Set ``wakeup`` after every commit that published an event, and tell ``on_published`` the
    time. Safe to call again."""
    global _wakeup_target, _on_published, _listening
    _wakeup_target = wakeup
    _on_published = on_published
    if not _listening:
        event.listen(Session, "after_commit", _after_commit)
        event.listen(Session, "after_transaction_end", _after_transaction_end)
        _listening = True


# --- relay -------------------------------------------------------------------------------
Subscriber = Callable[[AsyncSession, Envelope], Awaitable[None]]
"""``async fn(session, envelope)``. A subscriber runs inside the relay's transaction and
savepoint: it must not commit or roll back the session. Raising fails the event, and the
savepoint undoes the subscriber's writes."""


def _describe(exc: Exception) -> str:
    """What is kept of a failure: class names, a SQLSTATE and a `public_detail`, never a message.

    Messages can carry personal data (a database's DETAIL shows key values, a subscriber's
    own message may name an email), so str(exc) is never stored.
    """
    name = type(exc).__name__
    # Our own exceptions may name what failed without data, such as "booking_accepted.email.body".
    detail = getattr(exc, "public_detail", None)
    if isinstance(detail, str) and detail:
        name = f"{name}: {detail}"
    if isinstance(exc, DBAPIError) and exc.orig is not None:
        orig = exc.orig
        code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
        name = f"{name}: {type(orig).__name__}" + (f" (sqlstate {code})" if code else "")
    return name[:_MAX_ERROR_LENGTH]


def _cause(payload: Any) -> str | None:
    """The id of the request that published the event."""
    cause = payload.get("correlation_id") if isinstance(payload, dict) else None
    return cause if isinstance(cause, str) else None


@contextmanager
def _handling(event_type: str, payload: Any) -> Iterator[None]:
    """The event's part of the trace, which leads back to the request that caused it. That
    request's id is also in every log line meanwhile. `payload` may be damaged."""
    saved = payload if isinstance(payload, dict) else {}
    cause = _cause(payload)
    known = event_type if event_type in EVENT_TYPES else "other"
    with (
        structlog.contextvars.bound_contextvars(**({"caused_by": cause} if cause else {})),
        span(
            f"event {known}",
            {"request_id": cause} if cause else None,
            links=link_to(saved.get("trace_parent")),
        ),
    ):
        yield


class OutboxRelay(Step):
    """Hands due events to their subscribers (D§7.4).

    One transaction per batch, a SAVEPOINT per event: a subscriber's writes are committed
    together with the event's `processed` mark, so each event takes effect exactly once,
    and one bad event never holds up the others. SKIP LOCKED lets several relays run.
    """

    name = "outbox"

    def __init__(
        self,
        *,
        metrics: Metrics | None = None,
        on_dead: Callable[[list[str]], Awaitable[None]] | None = None,
        batch_size: int = BATCH_SIZE,
        clock: Callable[[], datetime] = utc_now,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self._subscribers: dict[str, list[Subscriber]] = {}
        self._metrics = metrics
        self._on_dead = on_dead  # told the types of the events given up on, after each batch
        self._batch_size = batch_size
        self._clock = clock
        self._rng = rng

    def subscribe(self, event_type: str, fn: Subscriber) -> None:
        if event_type not in EVENT_TYPES:
            raise ValueError(f"{event_type} is not a registered event")
        self._subscribers.setdefault(event_type, []).append(fn)

    def subscribers(self, event_type: str) -> list[Subscriber]:
        return list(self._subscribers.get(event_type, ()))

    async def run(self, sessions: Sessions) -> StepResult:
        # available_at is the database clock, now the app clock: skew only delays by the skew.
        now = self._clock()
        outcomes: list[tuple[str, str, float]] = []
        async with sessions() as session, session.begin():
            due = (
                select(
                    OutboxEvent.id,
                    OutboxEvent.type,
                    OutboxEvent.attempts,
                    OutboxEvent.payload,
                    OutboxEvent.created_at,
                )
                .where(OutboxEvent.status == OutboxStatus.pending, OutboxEvent.available_at <= now)
                .order_by(OutboxEvent.available_at, OutboxEvent.id)
                .limit(self._batch_size)
                .with_for_update(skip_locked=True)
            )
            rows = (await session.execute(due)).all()
            for event_id, event_type, attempts, payload, created_at in rows:
                age = (now - created_at).total_seconds()
                try:
                    with _handling(event_type, payload):
                        async with session.begin_nested():
                            envelope = Envelope.model_validate(payload)
                            for fn in self._subscribers.get(event_type, ()):
                                await fn(session, envelope)
                except Exception as exc:
                    with structlog.contextvars.bound_contextvars(caused_by=_cause(payload)):
                        dead = await self._failed(
                            session, event_id, event_type, attempts + 1, exc, now
                        )
                    outcomes.append((event_type, "dead" if dead else "failed", age))
                else:
                    await session.execute(
                        update(OutboxEvent)
                        .where(OutboxEvent.id == event_id)
                        .values(status=OutboxStatus.processed, processed_at=now)
                    )
                    outcomes.append((event_type, "processed", age))
            next_due = await session.scalar(
                select(func.min(OutboxEvent.available_at)).where(
                    OutboxEvent.status == OutboxStatus.pending
                )
            )
        if self._metrics is not None:  # only now is any of it true
            for event_type, outcome, age in outcomes:
                known = event_type if event_type in EVENT_TYPES else "other"
                self._metrics.event(known, outcome, age)
        dead_types = sorted(
            {event_type for event_type, outcome, _ in outcomes if outcome == "dead"}
        )
        if dead_types and self._on_dead is not None:
            await self._on_dead(dead_types)
        return StepResult(done=len(rows), next_due=next_due)

    async def _failed(
        self,
        session: AsyncSession,
        event_id: uuid.UUID,
        event_type: str,
        attempts: int,
        exc: Exception,
        now: datetime,
    ) -> bool:
        """Whether that was its last attempt."""
        dead = attempts >= MAX_EVENT_ATTEMPTS
        values: dict[str, Any] = {"attempts": attempts, "last_error": _describe(exc)}
        if dead:
            values["status"] = OutboxStatus.dead
        else:
            values["available_at"] = now + backoff_delay(attempts, self._rng)
        await session.execute(update(OutboxEvent).where(OutboxEvent.id == event_id).values(values))
        fields = {"event_id": str(event_id), "event_type": event_type, "attempts": attempts}
        if dead:
            log.error("event_dead", **fields, error_type=type(exc).__name__)
        else:
            log.warning("event_failed", **fields, error_type=type(exc).__name__)
        return dead


async def oldest_pending(session: AsyncSession) -> datetime | None:
    """When the oldest event that waits to be handled was created."""
    return await session.scalar(
        select(func.min(OutboxEvent.created_at)).where(OutboxEvent.status == OutboxStatus.pending)
    )
