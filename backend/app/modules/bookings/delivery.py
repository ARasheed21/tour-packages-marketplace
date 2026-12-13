"""Sending what people are told about bookings, within limits."""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from typing import Annotated

import structlog
from fastapi import BackgroundTasks, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rate_limit
from app.core.deps import EmailSenderDep
from app.core.email import Email, EmailSender, send_quietly
from app.core.rate_limit import RateLimitedError, RateLimiterDep

log = structlog.get_logger()


async def _deliver(session: AsyncSession, sender: EmailSender, emails: list[Email]) -> None:
    try:
        # The session stays open until this is done, so first give its connection back.
        await session.commit()
    except Exception as exc:  # everything was saved before the response
        log.warning("release_failed", exc_info=exc)
    await send_quietly(sender, *emails)


class BookingEmails:
    """Sends what a service has to tell, after the response: it can take seconds."""

    def __init__(
        self, tasks: BackgroundTasks, sender: EmailSenderDep, limiter: RateLimiterDep
    ) -> None:
        self.tasks, self.sender, self.limiter = tasks, sender, limiter

    def send_later(
        self, session: AsyncSession, emails: Sequence[Email], caused_by: uuid.UUID
    ) -> None:
        allowed = [email for email in emails if self._allowed(email, caused_by)]
        if allowed:
            self.tasks.add_task(_deliver, session, self.sender, allowed)

    def write_later(
        self,
        session: AsyncSession,
        write: Callable[[], Awaitable[list[Email]]],
        caused_by: uuid.UUID,
    ) -> None:
        """For emails that still need the database. What they are about is saved, so neither
        waiting for them nor their trouble may reach the person who did it."""

        async def task() -> None:
            allowed = [email for email in await write() if self._allowed(email, caused_by)]
            await _deliver(session, self.sender, allowed)

        self.tasks.add_task(task)

    def _allowed(self, email: Email, caused_by: uuid.UUID) -> bool:
        try:
            self.limiter.hit(rate_limit.BOOKING_EMAILS, "booking-email-by", str(caused_by))
            self.limiter.hit(rate_limit.BOOKING_EMAILS, "booking-email-to", email.to)
        except RateLimitedError:
            log.warning("booking_email_skipped", reason="daily limit")
            return False
        return True


BookingEmailsDep = Annotated[BookingEmails, Depends()]
