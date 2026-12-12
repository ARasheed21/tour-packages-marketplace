"""Tell a person by email when the API breaks, instead of waiting for a user to complain."""

import time

from starlette.types import Scope

from app.core.email import Email, send_quietly

COOLDOWN_SECONDS = 3600  # one broken route must not use up the day's emails
RETRY_SECONDS = 300  # when the alert itself could not be sent


class ErrorAlerts:
    def __init__(self, to: str | None) -> None:
        self.to = to
        self._quiet_until = 0.0

    async def unexpected_error(self, scope: Scope, exc: Exception, request_id: str) -> None:
        """Call it after the response. Does nothing if nobody is named, or one went out recently."""
        now = time.monotonic()
        if self.to is None or now < self._quiet_until:
            return
        self._quiet_until = now + COOLDOWN_SECONDS
        # Not the message of the error: it can quote personal data.
        email = Email(
            to=self.to,
            subject="The API had an unexpected error",
            body=f"{type(exc).__name__} in {scope['method']} {scope['path']}\n"
            f"Request id: {request_id}\n\n"
            "Search the logs for the request id. For the next hour, other errors are only logged.",
        )
        if not await send_quietly(scope["app"].state.email_sender, email):
            self._quiet_until = now + RETRY_SECONDS
