"""Closing booking requests nobody will answer any more."""

import asyncio
import random
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta
from typing import Any, Literal

import structlog
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.alerts import Problem
from app.core.background import background_run
from app.core.clock import utc_now
from app.core.errors import ConflictError
from app.core.jobs import count_item_failures, item_failed
from app.gateway.tracing import failed
from app.modules.bookings.models import Booking, CancelledBy, CompletedBy, ExpiredReason
from app.modules.bookings.repository import BookingRepository
from app.modules.bookings.states import BookingAction
from app.modules.bookings.workflow import apply_action, close_request_of_suspended
from app.modules.settings.service import load_settings

log = structlog.get_logger()

Sessions = async_sessionmaker[AsyncSession]


async def apply_many(
    session: AsyncSession,
    booking_ids: Sequence[uuid.UUID],
    action: BookingAction,
    *,
    actor_id: uuid.UUID | None,
    audit_reason: str,
    request: Request | None = None,
    cancelled_by: CancelledBy | None = None,
    expired_reason: ExpiredReason | None = None,
    by: CompletedBy | None = None,
    after_days: int | None = None,
    **texts: Any,
) -> list[uuid.UUID]:
    """Apply an action to many bookings and return the ones it moved.

    Each gets its own short transaction, which this commits. So this never holds locks on two
    tours at once, and a request that someone answers first, or that fails, does not affect
    the others."""
    closed = []
    for booking_id in booking_ids:
        try:
            booking = await session.get_one(Booking, booking_id)
            await apply_action(
                session,
                booking,
                action,
                actor_id=actor_id,
                request=request,
                audit_reason=audit_reason,
                cancelled_by=cancelled_by,
                expired_reason=expired_reason,
                by=by,
                after_days=after_days,
                **texts,
            )
            await session.commit()
        except ConflictError:  # answered or cancelled a moment ago
            await session.rollback()
        except Exception as exc:
            await session.rollback()
            log.error("booking_close_failed", booking_id=str(booking_id), exc_info=exc)
            item_failed()
        else:
            closed.append(booking_id)
    return closed


# At most this many requests per sweep: the tick must stay short. The rest wait for the next.
EXPIRY_BATCH = 200


async def close_unanswered(sessions: Sessions) -> list[uuid.UUID]:
    """Expire every request that waited longer than the platform allows (no_answer), or whose
    tour started before anyone answered (date_passed)."""
    async with sessions() as session:
        hours = (await load_settings(session)).pending_booking_expiry_hours
        now = utc_now()
        due = await BookingRepository(session).pending_due(
            now, now - timedelta(hours=hours), EXPIRY_BATCH
        )
        await session.commit()
        note = {
            ExpiredReason.no_answer: f"The provider did not answer within {hours} "
            f"{'hour' if hours == 1 else 'hours'}, so this request expired.",
            ExpiredReason.date_passed: "The tour started before the provider answered, "
            "so this request expired.",
        }
        closed = []
        for reason in note:
            closed += await apply_many(
                session,
                [booking_id for booking_id, why in due if why is reason],
                BookingAction.expire,
                actor_id=None,
                audit_reason=reason.value,
                expired_reason=reason,
                note=note[reason],
            )
    if closed:
        log.info("unanswered_bookings_expired", count=len(closed))
    return closed


# How long an admin waits for the requests of a suspended provider. The rest follows by itself.
SUSPENDING_SECONDS = 5.0


async def close_requests_of_suspended(
    session: AsyncSession,
    *,
    provider_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    request: Request | None = None,
    seconds: float = 20.0,
) -> list[uuid.UUID]:
    """Close what suspended providers can no longer answer, or be paid for: of one of them right
    after the suspension is committed, or of all of them in the background.

    Each has a short transaction of its own, so however many there are, the suspension stands."""
    stop = time.monotonic() + seconds
    due = await BookingRepository(session).uncertain_of_suspended(provider_id)
    await session.commit()
    closed = []
    for booking_id in due:
        if time.monotonic() >= stop:
            break
        try:
            moved = await close_request_of_suspended(
                session, booking_id, actor_id=actor_id, request=request
            )
            await session.commit()
        except Exception as exc:
            await session.rollback()
            log.error("booking_close_failed", booking_id=str(booking_id), exc_info=exc)
            item_failed()
        else:
            if moved:
                closed.append(booking_id)
    if len(closed) < len(due):
        log.info("suspended_requests_left", closed=len(closed), due=len(due))
    return closed


async def finish_suspensions(sessions: Sessions, *, seconds: float = 20.0) -> list[uuid.UUID]:
    """What was left when a provider with many requests was suspended."""
    async with sessions() as session:
        return await close_requests_of_suspended(session, seconds=seconds)


# How a booking stands at the payment company: the port is app/integrations/payments.py.
AskPayment = Callable[[AsyncSession, uuid.UUID], Awaitable[Literal["paid", "unpaid", "unknown"]]]

PAYMENT_BATCH = 1000


async def close_unpaid(
    sessions: Sessions,
    ask: AskPayment,
    *,
    grace: timedelta,
    give_up: timedelta,
    seconds: float = 20.0,
) -> list[uuid.UUID]:
    """Expire the accepted bookings that weren't paid in time.

    Whoever pays in the last minute may still be on the payment page, so nothing happens during
    `grace` after the deadline, and `ask` looks for a payment whose message never came. While it
    can't say, the booking is left for the next run, until `give_up`."""
    stop = time.monotonic() + seconds
    closed: list[uuid.UUID] = []
    async with sessions() as session:
        now = utc_now()
        due = await BookingRepository(session).payment_due(now - grace, PAYMENT_BATCH)
        await session.commit()
        # Each may be a call to the payment company, so the time can run out before the end. In
        # another order every time, those that can't be decided yet never keep the rest waiting.
        random.shuffle(due)
        for booking_id, deadline in due:
            if time.monotonic() >= stop:
                break
            try:
                state = await ask(session, booking_id)
            except Exception as exc:
                await session.rollback()
                log.error("payment_ask_failed", booking_id=str(booking_id), exc_info=exc)
                item_failed()
                state = "unknown"
            if state == "paid" or (state == "unknown" and now < deadline + give_up):
                continue
            # A payment that arrives right now holds the booking's lock: one of the two wins,
            # and the other sees it.
            closed += await apply_many(
                session,
                [booking_id],
                BookingAction.payment_timeout,
                actor_id=None,
                audit_reason=ExpiredReason.payment_timeout.value,
            )
    if closed:
        log.info("unpaid_bookings_expired", count=len(closed))
    return closed


# At most this many bookings complete per tick. The rest wait for the next.
COMPLETION_BATCH = 200


async def complete_due(sessions: Sessions) -> list[uuid.UUID]:
    """Complete the accepted bookings whose tour ended the configured number of days ago,
    unless the traveler reported a problem. Safe to run twice at once: each booking is
    locked and checked again before it changes, so it completes once."""
    async with sessions() as session:
        days = (await load_settings(session)).auto_complete_after_days
        due = await BookingRepository(session).completion_due(utc_now(), days, COMPLETION_BATCH)
        await session.commit()
        closed = await apply_many(
            session,
            due,
            BookingAction.auto_complete,
            actor_id=None,
            audit_reason="auto_complete",
            by=CompletedBy.system,
            after_days=days,
        )
    if closed:
        log.info("bookings_auto_completed", count=len(closed))
    return closed


async def run_expiry_loop(
    sessions: Sessions,
    interval_seconds: float,
    also: Callable[[], Awaitable[object]] | None = None,
    report: Callable[[Sequence[Problem]], Awaitable[None]] | None = None,
) -> None:
    """Sweep now and then forever. Safe to run in several processes at once. Each closed
    request publishes its event, so the travelers are notified by the worker."""
    while True:
        problems = []
        with background_run("booking_expiry") as current, count_item_failures() as failures:
            try:
                await close_unanswered(sessions)
                await finish_suspensions(sessions)
                if also is not None:
                    await also()
            except Exception as exc:  # such as a database that is still waking up
                failed(current, type(exc).__name__)
                log.error("booking_expiry_failed", exc_info=exc)
                problems.append(
                    Problem(
                        "booking_loop", "The loop that closes bookings failed 3 times.", after=3
                    )
                )
        if failures.count:
            problems.append(
                Problem(
                    "booking_loop:items",
                    f"The loop that closes bookings could not handle {failures.count} of them.",
                )
            )
        if problems and report is not None:
            await report(problems)
        await asyncio.sleep(interval_seconds)
