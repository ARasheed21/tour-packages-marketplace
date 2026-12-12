import base64
import json
from typing import Any

import httpx
import pytest
import structlog

from app.core import email
from app.core.config import get_settings
from app.core.email import (
    Email,
    LoggingEmailSender,
    MailjetEmailSender,
    create_email_sender,
    send_quietly,
)

TAKEN = {"Messages": [{"Status": "success"}]}
REFUSED = {
    "Messages": [
        {
            "Status": "error",
            "Errors": [{"ErrorCode": "send-0008", "ErrorMessage": "sara@example.com"}],
        }
    ]
}


def _sender(status: int, seen: list[httpx.Request], answer: Any = None) -> MailjetEmailSender:
    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=answer)

    transport = httpx.MockTransport(respond)
    return MailjetEmailSender("the-key", "the-secret", "no-reply@x.com", "Tours", transport)


async def test_mailjet_request() -> None:
    seen: list[httpx.Request] = []
    await _sender(200, seen, TAKEN).send("sara@example.com", "Hi", "Code: 123")
    [request] = seen
    assert str(request.url) == "https://api.mailjet.com/v3.1/send"
    expected = base64.b64encode(b"the-key:the-secret").decode()
    assert request.headers["authorization"] == f"Basic {expected}"
    assert json.loads(request.content) == {
        "Messages": [
            {
                "From": {"Email": "no-reply@x.com", "Name": "Tours"},
                "To": [{"Email": "sara@example.com"}],
                "Subject": "Hi",
                "TextPart": "Code: 123",
            }
        ]
    }


@pytest.mark.parametrize("status", [200, 403])
async def test_a_refused_message_is_a_failure_whatever_the_status(
    status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    logs = structlog.testing.LogCapture()
    monkeypatch.setattr(email, "log", structlog.wrap_logger(None, processors=[logs]))
    sender = _sender(status, [], REFUSED)
    assert not await send_quietly(sender, Email("sara@example.com", "Hi", "Code: 123"))
    [entry] = logs.entries
    assert (entry["event"], entry["code"]) == ("email_failed", "send-0008")
    assert "sara@" not in str(entry)


async def test_a_failure_is_logged_without_private_data(monkeypatch: pytest.MonkeyPatch) -> None:
    logs = structlog.testing.LogCapture()
    monkeypatch.setattr(email, "log", structlog.wrap_logger(None, processors=[logs]))
    await send_quietly(
        _sender(401, []),
        Email("sara@example.com", "Hi", "Code: 123"),
        Email("omar@example.com", "Hi", "Code: 456"),
    )
    entry, other = logs.entries  # the first failure does not stop the second email
    assert other["event"] == "email_failed"
    assert (entry["event"], entry["status"]) == ("email_failed", 401)
    text = str(entry)
    assert "sara@" not in text and "123" not in text and "the-" not in text


def test_sender_follows_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    assert isinstance(create_email_sender(settings), LoggingEmailSender)
    monkeypatch.setenv("MAILJET_API_KEY", "key")
    monkeypatch.setenv("MAILJET_SECRET_KEY", "secret")
    monkeypatch.setenv("EMAIL_FROM", "no-reply@x.com")
    assert isinstance(create_email_sender(type(settings)(_env_file=None)), MailjetEmailSender)
