from dataclasses import dataclass
from typing import Protocol

import httpx
import structlog

from app.core.config import Settings
from app.core.logging import mask_email

log = structlog.get_logger("email")


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    body: str


class EmailSender(Protocol):
    async def send(self, to: str, subject: str, body: str) -> None: ...


class LoggingEmailSender:
    """Records that an email would be sent. Never logs the body (it holds codes)."""

    async def send(self, to: str, subject: str, body: str) -> None:
        log.info("email_simulated", to=mask_email(to), subject=subject)


class BrevoEmailSender:
    """Sends through Brevo's web API, because free hosting often blocks the SMTP ports."""

    URL = "https://api.brevo.com/v3/smtp/email"

    def __init__(
        self,
        api_key: str,
        sender: str,
        sender_name: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.sender = {"email": sender, "name": sender_name}
        self.transport = transport

    async def send(self, to: str, subject: str, body: str) -> None:
        payload = {
            "sender": self.sender,
            "to": [{"email": to}],
            "subject": subject,
            "textContent": body,
        }
        async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
            response = await client.post(self.URL, json=payload, headers={"api-key": self.api_key})
            response.raise_for_status()
        log.info("email_sent", to=mask_email(to), subject=subject)


def create_email_sender(settings: Settings) -> EmailSender:
    if settings.brevo_api_key and settings.email_from:
        return BrevoEmailSender(
            settings.brevo_api_key.get_secret_value(),
            settings.email_from,
            settings.email_from_name,
        )
    return LoggingEmailSender()


async def send_quietly(sender: EmailSender, *emails: Email) -> bool:
    """For use after the response: nobody is left to tell about a failure, so log it.

    Returns whether all of them were sent."""
    sent = True
    for email in emails:
        try:
            await sender.send(email.to, email.subject, email.body)
        except Exception as exc:
            sent = False
            # Not the traceback: it may quote the request.
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            log.error(
                "email_failed", to=mask_email(email.to), error=type(exc).__name__, status=status
            )
    return sent
