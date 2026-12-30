"""Tell a person by email when the API breaks, instead of waiting for a user to complain."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass

import structlog
from starlette.types import Scope

from app.core.daily import count_today, forget_today
from app.core.email import Email, EmailSender, send_quietly
from app.core.pauses import claim, set_pause
from app.core.worker import Sessions

log = structlog.get_logger()

COOLDOWN_SECONDS = 3600  # one broken route must not use up the day's emails
RETRY_SECONDS = 300  # when the alert itself could not be sent
DATABASE_SECONDS = 2.0  # it may be what is broken


@dataclass(frozen=True)
class Problem:
    """Something that went wrong in the background, where no user sees it."""

    name: str  # the same problem has the same name, and is reported once a day
    text: str  # one sentence, without personal data
    after: int = 1  # report it when it happens this many times in a day


class ErrorAlerts:
    """Each kind of problem has its own cooldown, so one never hides the other. All copies of the
    API share it."""

    def __init__(
        self,
        to: str | None,
        sender: Callable[[], EmailSender],
        sessions: Callable[[], Sessions],
    ) -> None:
        self.to = to
        self._sender = sender
        self._sessions = sessions
        self._quiet_until: dict[str, float] = {}

    async def unexpected_error(self, scope: Scope, exc: Exception, request_id: str) -> None:
        """Call it after the response. Does nothing if nobody is named, or one went out recently."""
        # Not the message of the error: it can quote personal data.
        await self._send(
            "error",
            "The API had an unexpected error",
            f"{type(exc).__name__} in {scope['method']} {scope['path']}\n"
            f"Request id: {request_id}\n\n"
            "Search the logs for the request id. For the next hour, other errors are only logged.",
        )

    async def database_unavailable(self) -> None:
        await self._send(
            "database",
            "The database can't be reached",
            "Visitors get an error, because the API can't reach its database.\n\n"
            "What to do: docs/runbooks/incidents.md. For the next hour, this is only logged.",
        )

    async def deliveries_failing(self, count: int) -> None:
        """Notification emails that were just given up on."""
        await self._send(
            "deliveries",
            "Notification emails are failing",
            f"{count} {'email' if count == 1 else 'emails'} could not be delivered and will not "
            "be tried again.\n\n"
            "An admin can see why at /api/v1/admin/notifications?status=dead and retry them. "
            "For the next hour, further ones are only logged.",
        )

    async def reset_emails_capped(self) -> None:
        """Nobody gets a reset code for now, which only a person can judge."""
        await self._send(
            "reset_emails",
            "Password reset emails reached their daily limit",
            "More people asked for a password reset in the last 24 hours than "
            "RESET_EMAIL_DAILY_CAP allows, so new requests get no email for now.\n\n"
            "Many requests at once are usually someone abusing the form: look at the addresses "
            "in the logs. If they are real people, raise the setting.",
        )

    async def payments(self, kind: str, subject: str, body: str) -> None:
        """A payment or an exchange rate that a person has to look at. Each is also in the log,
        and stays marked on the booking, whatever the cooldown hides."""
        await self._send(kind, subject, body)

    async def report(self, kind: str, subject: str, body: str) -> bool:
        """Something that a daily check found. Whether it is dealt with: sent, or nobody is named.
        If not, the check should run again."""
        return await self._send(kind, subject, body) or self.to is None

    async def background(self, problems: Iterable[Problem]) -> None:
        """Failed background work, all in one email. Each problem at most once a day, which the
        database remembers: the server restarts between most runs of the jobs, and one that
        keeps failing would use up the day's emails."""
        if self.to is None:
            return
        news = [problem for problem in problems if await self._is_news(problem)]
        if not news:
            return
        lines = "\n".join(f"- {problem.text}" for problem in news)
        email = Email(
            self.to,
            "Background work is failing",
            f"{lines}\n\n"
            "The log says why, and is only kept for some days. The same problem is reported "
            "again tomorrow if it is still there. What to do: docs/runbooks/incidents.md.",
        )
        if not await send_quietly(self._sender(), email):
            for problem in news:
                await self._forget(problem)

    async def _is_news(self, problem: Problem) -> bool:
        try:
            return await count_today(self._sessions(), _alert(problem)) == problem.after
        except Exception as exc:  # the database may be the problem: remember it here
            log.warning("alert_count_failed", error=type(exc).__name__)
        now = time.monotonic()
        if now < self._quiet_until.get(_alert(problem), 0.0):
            return False
        self._quiet_until[_alert(problem)] = now + COOLDOWN_SECONDS
        return True

    async def _forget(self, problem: Problem) -> None:
        self._quiet_until.pop(_alert(problem), None)
        try:
            await forget_today(self._sessions(), _alert(problem))
        except Exception as exc:
            log.warning("alert_count_failed", error=type(exc).__name__)

    async def _send(self, kind: str, subject: str, body: str) -> bool:
        now = time.monotonic()
        if self.to is None or now < self._quiet_until.get(kind, 0.0):
            return False
        self._quiet_until[kind] = now + COOLDOWN_SECONDS
        first = await self._first_copy(kind)
        if first is False:
            # Another copy of the API is telling them. If that didn't work, we try next time.
            self._quiet_until[kind] = now + RETRY_SECONDS
            return False
        sent = await send_quietly(self._sender(), Email(self.to, subject, body))
        if sent and first:
            await self._ask(lambda sessions: set_pause(sessions, kind, COOLDOWN_SECONDS))
        if not sent:
            self._quiet_until[kind] = now + RETRY_SECONDS
        return sent

    async def _first_copy(self, kind: str) -> bool | None:
        """None: nobody knows, and then each copy tells. Better two emails than none."""
        if kind == "database":
            return None
        # A short pause until the email is sent: a copy that dies before that must not keep the
        # others quiet for an hour.
        return await self._ask(lambda sessions: claim(sessions, kind, RETRY_SECONDS))

    async def _ask[T](self, question: Callable[[Sessions], Awaitable[T]]) -> T | None:
        """None: the database didn't answer, and an alert doesn't wait for it."""
        try:
            async with asyncio.timeout(DATABASE_SECONDS):
                return await question(self._sessions())
        except Exception as exc:
            log.warning("alert_pause_failed", error=type(exc).__name__)
            return None


def _alert(problem: Problem) -> str:
    return f"alert:{problem.name}"
