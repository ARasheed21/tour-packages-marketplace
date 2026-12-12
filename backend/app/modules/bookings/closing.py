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
from app.modules.bookings.models import Booking
from app.modules.bookings.repository import BookingRepository
from app.modules.bookings.states import BookingAction
from app.modules.bookings.workflow import apply_action
from app.modules.settings.service import load_settings

log = structlog.get_logger()

Sessions = async_sessionmaker[AsyncSession]


async def close_pending(
    sessions: Sessions,
    booking_ids: Sequence[uuid.UUID],
    action: BookingAction,
    *,
    actor_id: uuid.UUID | None,
    audit_reason: str,
    request: Request | None = None,
    **texts: Any,
) -> list[uuid.UUID]:
    """Apply an action to many requests and return the ones it closed.

    Each gets its own short transaction. So this never holds locks on two tours at once, and
    a request that someone answers first, or that fails, does not affect the others."""
    closed = []
    for booking_id in booking_ids:
        async with sessions() as session:
            try:
                booking = await session.get(Booking, booking_id)
                if booking is None:
                    continue
                await apply_action(
                    session,
                    booking,
                    action,
                    actor_id=actor_id,
                    request=request,
                    audit_reason=audit_reason,
                    **texts,
                )
                await session.commit()
            except ConflictError:
                continue  # answered or cancelled a moment ago
            except Exception as exc:
                log.error("booking_close_failed", booking_id=str(booking_id), exc_info=exc)
                continue
        closed.append(booking_id)
    return closed


async def close_unanswered(sessions: Sessions) -> list[uuid.UUID]:
    """Close every request that has waited longer than the platform allows."""
    async with sessions() as session:
        hours = (await load_settings(session)).pending_booking_expiry_hours
        waiting = await BookingRepository(session).pending_since(utc_now() - timedelta(hours=hours))
    closed = await close_pending(
        sessions,
        waiting,
        BookingAction.expire,
        actor_id=None,
        audit_reason="no_answer",
        note=f"The provider did not answer within {hours} {'hour' if hours == 1 else 'hours'}, "
        "so this request was closed.",
    )
    if closed:
        log.info("unanswered_bookings_closed", count=len(closed))
    return closed


async def run_expiry_loop(sessions: Sessions, interval_seconds: float) -> None:
    """Sweep now and then forever. Safe to run in several processes at once."""
    while True:
        try:
            await close_unanswered(sessions)
        except Exception as exc:  # such as a database that is still waking up
            log.error("booking_expiry_failed", exc_info=exc)
        await asyncio.sleep(interval_seconds)
