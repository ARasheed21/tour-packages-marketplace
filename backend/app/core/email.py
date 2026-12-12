import re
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


class EmailRefusedError(Exception):
    """Holds the service's status and error code only: its messages can quote the email."""

    def __init__(self, status: int, code: str | None) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


class MailjetEmailSender:
    """Sends through Mailjet's web API, because free hosting often blocks the SMTP ports."""

    URL = "https://api.mailjet.com/v3.1/send"

    def __init__(
        self,
        api_key: str,
        secret_key: str,
        sender: str,
        sender_name: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.auth = httpx.BasicAuth(api_key, secret_key)
        self.sender = {"Email": sender, "Name": sender_name}
        self.transport = transport

    async def send(self, to: str, subject: str, body: str) -> None:
        message = {
            "From": self.sender,
            "To": [{"Email": to}],
            "Subject": subject,
            "TextPart": body,
        }
        async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
            response = await client.post(self.URL, json={"Messages": [message]}, auth=self.auth)
        if not (response.is_success and _accepted(response)):
            raise EmailRefusedError(response.status_code, _error_code(response))
        log.info("email_sent", to=mask_email(to), subject=subject)


def _accepted(response: httpx.Response) -> bool:
    """Mailjet judges each message by itself, so a good status alone does not mean it was taken."""
    return bool(response.json()["Messages"][0]["Status"] == "success")


def _error_code(response: httpx.Response) -> str | None:
    """Such as "send-0008". In the message's errors, or at the top if all of it was refused."""
    found = re.search(r'"ErrorCode"\s*:\s*"([\w-]{1,20})"', response.text)
    return found[1] if found else None


class GmailScriptSender:
    """Sends through scripts/gmail_sender.gs, which runs in somebody's Google account.

    For testing without a domain: Gmail allows 100 recipients a day."""

    def __init__(
        self,
        url: str,
        key: str,
        sender_name: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.url = url
        self.key = key
        self.sender_name = sender_name
        self.transport = transport

    async def send(self, to: str, subject: str, body: str) -> None:
        message = {
            "key": self.key,
            "to": to,
            "subject": subject,
            "body": body,
            "name": self.sender_name,
        }
        # Google runs the script first, and then redirects to its answer.
        async with httpx.AsyncClient(
            timeout=30, follow_redirects=True, transport=self.transport
        ) as client:
            response = await client.post(self.url, json=message)
        try:
            answer = response.json()
        except ValueError:  # one of Google's own pages: the script is off, or not open to anyone
            answer = {"error": "no_script"}
        if not (response.is_success and answer.get("ok") is True):
            raise EmailRefusedError(response.status_code, str(answer.get("error")))
        log.info("email_sent", to=mask_email(to), subject=subject)


def create_email_sender(settings: Settings) -> EmailSender:
    if settings.mailjet_api_key and settings.mailjet_secret_key and settings.email_from:
        return MailjetEmailSender(
            settings.mailjet_api_key.get_secret_value(),
            settings.mailjet_secret_key.get_secret_value(),
            settings.email_from,
            settings.email_from_name,
        )
    if settings.email_script_url and settings.email_script_key:
        return GmailScriptSender(
            settings.email_script_url.get_secret_value(),
            settings.email_script_key.get_secret_value(),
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
            refused = exc if isinstance(exc, EmailRefusedError) else None
            log.error(
                "email_failed",
                to=mask_email(email.to),
                error=type(exc).__name__,
                status=refused and refused.status,
                code=refused and refused.code,
            )
    return sent
