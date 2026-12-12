import json

import httpx
import pytest
import structlog

from app.core import email
from app.core.config import get_settings
from app.core.email import (
    BrevoEmailSender,
    Email,
    LoggingEmailSender,
    create_email_sender,
    send_quietly,
)


def _sender(status: int, seen: list[httpx.Request]) -> BrevoEmailSender:
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json={"messageId": "1"})

    return BrevoEmailSender("the-key", "no-reply@x.com", "Tours", httpx.MockTransport(answer))


async def test_brevo_request() -> None:
    seen: list[httpx.Request] = []
    await _sender(201, seen).send("sara@example.com", "Hi", "Code: 123")
    [request] = seen
    assert str(request.url) == "https://api.brevo.com/v3/smtp/email"
    assert request.headers["api-key"] == "the-key"
    assert json.loads(request.content) == {
        "sender": {"email": "no-reply@x.com", "name": "Tours"},
        "to": [{"email": "sara@example.com"}],
        "subject": "Hi",
        "textContent": "Code: 123",
    }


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
    assert "sara@" not in text and "123" not in text and "the-key" not in text


def test_sender_follows_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    assert isinstance(create_email_sender(settings), LoggingEmailSender)
    monkeypatch.setenv("BREVO_API_KEY", "key")
    monkeypatch.setenv("EMAIL_FROM", "no-reply@x.com")
    assert isinstance(create_email_sender(type(settings)(_env_file=None)), BrevoEmailSender)
