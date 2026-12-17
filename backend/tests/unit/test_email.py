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
    EmailRefusedError,
    GmailScriptSender,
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


SCRIPT = "https://script.google.com/macros/s/abc/exec"


def _script_sender(answer: httpx.Response, seen: list[httpx.Request]) -> GmailScriptSender:
    """Like Google: run the script, then redirect to a page with what it returned."""

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "POST":
            location = "https://script.googleusercontent.com/macros/echo?x=1"
            return httpx.Response(302, headers={"location": location})
        return answer

    return GmailScriptSender(SCRIPT, "the-key", "Tours", httpx.MockTransport(respond))


async def test_gmail_script_request() -> None:
    seen: list[httpx.Request] = []
    sender = _script_sender(httpx.Response(200, json={"ok": True, "error": None}), seen)
    await sender.send("sara@example.com", "Hi", "Code: 123")
    post, get = seen
    assert (str(post.url), get.method, get.content) == (SCRIPT, "GET", b"")
    assert json.loads(post.content) == {
        "key": "the-key",
        "to": "sara@example.com",
        "subject": "Hi",
        "body": "Code: 123",
        "name": "Tours",
    }


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (httpx.Response(200, json={"ok": False, "error": "daily_limit"}), "daily_limit"),
        (httpx.Response(200, text="<html>Sign in</html>"), "no_script"),
        (httpx.Response(404, text="<html>Not found</html>"), "no_script"),
    ],
)
async def test_gmail_script_failures(answer: httpx.Response, code: str) -> None:
    with pytest.raises(EmailRefusedError) as caught:
        await _script_sender(answer, []).send("sara@example.com", "Hi", "Code: 123")
    assert caught.value.code == code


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


def _kinds(sender: email.FailoverEmailSender) -> list[tuple[str, type]]:
    return [(name, type(s)) for name, s in sender.senders]


def test_sender_follows_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    assert _kinds(create_email_sender(settings)) == [("log", LoggingEmailSender)]
    monkeypatch.setenv("MAILJET_API_KEY", "key")
    monkeypatch.setenv("MAILJET_SECRET_KEY", "secret")
    monkeypatch.setenv("EMAIL_FROM", "no-reply@x.com")
    only_mailjet = create_email_sender(type(settings)(_env_file=None))
    assert _kinds(only_mailjet) == [("mailjet", MailjetEmailSender)]
    monkeypatch.setenv("EMAIL_SCRIPT_URL", SCRIPT)
    monkeypatch.setenv("EMAIL_SCRIPT_KEY", "key")
    both = create_email_sender(type(settings)(_env_file=None))
    assert _kinds(both) == [("gmail_script", GmailScriptSender), ("mailjet", MailjetEmailSender)]
    monkeypatch.setenv("EMAIL_PROVIDERS", '["mailjet", "gmail_script"]')
    flipped = create_email_sender(type(settings)(_env_file=None))
    assert _kinds(flipped) == [("mailjet", MailjetEmailSender), ("gmail_script", GmailScriptSender)]
