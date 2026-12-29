import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

import httpx
import structlog

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.logging import mask_email
from app.gateway import CircuitBreaker, GatewayMetrics, ResilientClient

log = structlog.get_logger("email")


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    body: str


class EmailSender(Protocol):
    async def send(self, to: str, subject: str, body: str) -> str | None:
        """Raises when the email was not taken. May return the provider's message id."""
        ...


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
        metrics: GatewayMetrics | None = None,
    ) -> None:
        self.auth = httpx.BasicAuth(api_key, secret_key)
        self.sender = {"Email": sender, "Name": sender_name}
        # Not retried: a repeated send could deliver the email twice. ProviderHealth below is
        # this sender's breaker (it also knows about quotas), so the client has none of its own.
        self.client = ResilientClient(
            "email.mailjet",
            timeout=10,
            transport=transport,
            breaker=CircuitBreaker.disabled(),
            metrics=metrics,
        )

    async def send(
        self, to: str, subject: str, body: str, *, custom_id: str | None = None
    ) -> str | None:
        """Returns Mailjet's message id. custom_id comes back in Mailjet's own logs."""
        message: dict[str, object] = {
            "From": self.sender,
            "To": [{"Email": to}],
            "Subject": subject,
            "TextPart": body,
        }
        if custom_id is not None:
            message["CustomID"] = custom_id
        response = await self.client.post(
            self.URL, safe=False, json={"Messages": [message]}, auth=self.auth
        )
        if not (response.is_success and _accepted(response)):
            raise EmailRefusedError(response.status_code, _error_code(response))
        log.info("email_sent", to=mask_email(to), subject=subject)
        return _message_id(response)


def _accepted(response: httpx.Response) -> bool:
    """Mailjet judges each message by itself, so a good status alone does not mean it was taken."""
    return bool(response.json()["Messages"][0]["Status"] == "success")


def _message_id(response: httpx.Response) -> str | None:
    try:
        return str(response.json()["Messages"][0]["To"][0]["MessageID"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None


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
        metrics: GatewayMetrics | None = None,
    ) -> None:
        self.url = url
        self.key = key
        self.sender_name = sender_name
        # Google runs the script first, and then redirects to its answer. Not retried either.
        self.client = ResilientClient(
            "email.gmail_script",
            timeout=30,
            transport=transport,
            follow_redirects=True,
            breaker=CircuitBreaker.disabled(),
            metrics=metrics,
        )

    async def send(self, to: str, subject: str, body: str) -> None:
        message = {
            "key": self.key,
            "to": to,
            "subject": subject,
            "body": body,
            "name": self.sender_name,
        }
        response = await self.client.post(self.url, safe=False, json=message)
        try:
            answer = response.json()
        except ValueError:  # one of Google's own pages: the script is off, or not open to anyone
            answer = {"error": "no_script"}
        if not (response.is_success and answer.get("ok") is True):
            raise EmailRefusedError(response.status_code, str(answer.get("error")))
        log.info("email_sent", to=mask_email(to), subject=subject)


# --- failover (spec D§9.3) -------------------------------------------------------------


class Outcome(StrEnum):
    sent = "sent"
    transient = "transient"  # may work later, or with another provider
    permanent = "permanent"  # no provider will take it, such as a bad address
    quota = "quota"  # this provider is out of emails until its day ends


_QUOTA_CODES = frozenset({"daily_limit"})
_PERMANENT_CODES = frozenset({"bad_address"})
_TRANSIENT_CODES = frozenset({"wrong_key", "no_script", "script_failed"})


def classify(exc: Exception) -> Outcome:
    """What a failure means for this email and for the provider that answered."""
    if isinstance(exc, EmailRefusedError):
        if exc.code in _QUOTA_CODES:
            return Outcome.quota
        if exc.code in _PERMANENT_CODES:
            return Outcome.permanent
        if exc.code in _TRANSIENT_CODES:
            return Outcome.transient
        if exc.status == 429:
            return Outcome.quota
        if exc.status in (401, 403):  # our keys: the breaker takes this provider out for a while
            return Outcome.transient
        if 400 <= exc.status < 500:
            return Outcome.permanent
        return Outcome.transient
    return Outcome.transient  # timeouts, connection errors and anything unexpected


def error_code(exc: Exception) -> str:
    """A short code for the attempt history. Never a message: those can quote the address."""
    if isinstance(exc, EmailRefusedError):
        return exc.code if exc.code and exc.code != "None" else f"http_{exc.status}"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.TransportError):
        return "connection"
    return type(exc).__name__[:40]


BREAKER_FAILURES = 3
BREAKER_PAUSE = timedelta(minutes=5)


def next_midnight(now: datetime) -> datetime:
    """The next 00:00 UTC, when the providers' daily quotas start again."""
    return datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=now.tzinfo)


class ProviderHealth:
    """Per process, in memory: which providers to leave out for now (D§9.3)."""

    def __init__(self, clock: Callable[[], datetime] = utc_now) -> None:
        self._clock = clock
        self._failures: dict[str, int] = {}
        self._skip_until: dict[str, datetime] = {}

    def available(self, name: str) -> bool:
        until = self._skip_until.get(name)
        return until is None or self._clock() >= until

    def record(self, name: str, outcome: Outcome) -> None:
        now = self._clock()
        if outcome is Outcome.quota:
            self._skip_until[name] = next_midnight(now)
            self._failures[name] = 0
            log.warning("email_provider_skipped", provider=name, reason="quota")
        elif outcome is Outcome.transient:
            self._failures[name] = self._failures.get(name, 0) + 1
            if self._failures[name] >= BREAKER_FAILURES:
                self._skip_until[name] = now + BREAKER_PAUSE
                self._failures[name] = 0
                log.warning("email_provider_skipped", provider=name, reason="failing")
        else:
            self._failures[name] = 0

    def next_available_at(self) -> datetime | None:
        """When the first provider that is left out comes back, if any is."""
        now = self._clock()
        waiting = [until for until in self._skip_until.values() if until > now]
        return min(waiting, default=None)


@dataclass
class ProviderTry:
    provider: str
    outcome: Outcome
    error_code: str | None
    started_at: datetime
    finished_at: datetime
    message_id: str | None = None


class NoProviderError(Exception):
    """Every provider is left out for now."""


class FailoverEmailSender:
    """Tries the providers in order: on a transient failure or a full quota the next one, on a
    permanent failure none (another provider will not fix a bad address)."""

    def __init__(
        self,
        senders: Sequence[tuple[str, EmailSender]],
        health: ProviderHealth,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.senders = list(senders)
        self.health = health
        self._clock = clock

    @property
    def providers(self) -> list[str]:
        return [name for name, _ in self.senders]

    async def deliver(
        self, to: str, subject: str, body: str, *, custom_id: str | None = None
    ) -> list[ProviderTry]:
        """One try per available provider until one takes it. Never raises."""
        tries: list[ProviderTry] = []
        for name, sender in self.senders:
            if not self.health.available(name):
                continue
            started = self._clock()
            try:
                if custom_id is not None and isinstance(sender, MailjetEmailSender):
                    message_id = await sender.send(to, subject, body, custom_id=custom_id)
                else:
                    message_id = await sender.send(to, subject, body)
            except Exception as exc:
                outcome = classify(exc)
                tries.append(ProviderTry(name, outcome, error_code(exc), started, self._clock()))
                self.health.record(name, outcome)
                log.warning(
                    "email_provider_failed",
                    provider=name,
                    outcome=outcome.value,
                    code=tries[-1].error_code,
                    to=mask_email(to),
                )
                if outcome is Outcome.permanent:
                    break
                continue
            self.health.record(name, Outcome.sent)
            tries.append(ProviderTry(name, Outcome.sent, None, started, self._clock(), message_id))
            break
        return tries

    async def send(self, to: str, subject: str, body: str) -> None:
        """For the direct path (password resets, alerts). Raises if nobody took it."""
        last: Exception | None = None
        for name, sender in self.senders:
            if not self.health.available(name):
                continue
            try:
                await sender.send(to, subject, body)
            except Exception as exc:
                outcome = classify(exc)
                self.health.record(name, outcome)
                last = exc
                if outcome is Outcome.permanent:
                    break
                continue
            self.health.record(name, Outcome.sent)
            return
        raise last or NoProviderError()


def _configured(settings: Settings, metrics: GatewayMetrics | None) -> dict[str, EmailSender]:
    found: dict[str, EmailSender] = {}
    if settings.email_script_url and settings.email_script_key:
        found["gmail_script"] = GmailScriptSender(
            settings.email_script_url.get_secret_value(),
            settings.email_script_key.get_secret_value(),
            settings.email_from_name,
            metrics=metrics,
        )
    if settings.mailjet_api_key and settings.mailjet_secret_key and settings.email_from:
        found["mailjet"] = MailjetEmailSender(
            settings.mailjet_api_key.get_secret_value(),
            settings.mailjet_secret_key.get_secret_value(),
            settings.email_from,
            settings.email_from_name,
            metrics=metrics,
        )
    return found


def create_email_sender(
    settings: Settings,
    health: ProviderHealth | None = None,
    metrics: GatewayMetrics | None = None,
) -> FailoverEmailSender:
    """The providers named in EMAIL_PROVIDERS, in that order, that have their settings. With
    none, emails are only logged."""
    configured = _configured(settings, metrics)
    senders: list[tuple[str, EmailSender]] = [
        (name, configured[name]) for name in settings.email_providers if name in configured
    ]
    if not senders:
        senders = [("log", LoggingEmailSender())]
    return FailoverEmailSender(senders, health or ProviderHealth())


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
