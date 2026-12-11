from typing import Protocol

import structlog

from app.core.logging import mask_email

log = structlog.get_logger("email")


class EmailSender(Protocol):
    async def send(self, to: str, subject: str, body: str) -> None: ...


class LoggingEmailSender:
    """MVP sender: records that an email would be sent. Never logs the body (it holds codes)."""

    async def send(self, to: str, subject: str, body: str) -> None:
        log.info("email_simulated", to=mask_email(to), subject=subject)
