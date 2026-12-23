"""Tell a person by email when the API breaks, instead of waiting for a user to complain."""

import time
from collections.abc import Callable

from starlette.types import Scope

from app.core.email import Email, EmailSender, send_quietly

COOLDOWN_SECONDS = 3600  # one broken route must not use up the day's emails
RETRY_SECONDS = 300  # when the alert itself could not be sent


class ErrorAlerts:
    """Each kind of problem has its own cooldown, so one never hides the other."""

    def __init__(self, to: str | None, sender: Callable[[], EmailSender]) -> None:
        self.to = to
        self._sender = sender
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

    async def _send(self, kind: str, subject: str, body: str) -> None:
        now = time.monotonic()
        if self.to is None or now < self._quiet_until.get(kind, 0.0):
            return
        self._quiet_until[kind] = now + COOLDOWN_SECONDS
        if not await send_quietly(self._sender(), Email(self.to, subject, body)):
            self._quiet_until[kind] = now + RETRY_SECONDS
