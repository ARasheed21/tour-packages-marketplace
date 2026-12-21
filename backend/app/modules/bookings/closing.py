"""Closing booking requests nobody will answer any more."""

import asyncio
import uuid
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import structlog
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.errors import ConflictError
from app.modules.bookings.events import CancelledBy
from app.modules.bookings.models import Booking, CompletedBy, ExpiredReason
from app.modules.bookings.repository import BookingRepository
from app.modules.bookings.states import BookingAction
from app.modules.bookings.workflow import apply_action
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
        for reason in ExpiredReason:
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


async def run_expiry_loop(sessions: Sessions, interval_seconds: float) -> None:
    """Sweep now and then forever. Safe to run in several processes at once. Each closed
    request publishes its event, so the travelers are notified by the worker."""
    while True:
        try:
            await close_unanswered(sessions)
        except Exception as exc:  # such as a database that is still waking up
            log.error("booking_expiry_failed", exc_info=exc)
        await asyncio.sleep(interval_seconds)
