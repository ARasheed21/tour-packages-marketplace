"""Gmail script first, Mailjet when it fails or is full (spec D§9.3)."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.core.email import (
    EmailRefusedError,
    FailoverEmailSender,
    NoProviderError,
    Outcome,
    ProviderHealth,
    classify,
    send_quietly,
)


@pytest.mark.parametrize(
    ("exc", "outcome"),
    [
        (EmailRefusedError(200, "daily_limit"), Outcome.quota),
        (EmailRefusedError(200, "bad_address"), Outcome.permanent),
        (EmailRefusedError(200, "wrong_key"), Outcome.transient),
        (EmailRefusedError(404, "no_script"), Outcome.transient),
        (EmailRefusedError(200, "script_failed"), Outcome.transient),
        (EmailRefusedError(429, None), Outcome.quota),
        (EmailRefusedError(401, None), Outcome.transient),
        (EmailRefusedError(403, None), Outcome.transient),
        (EmailRefusedError(400, "send-0008"), Outcome.permanent),
        (EmailRefusedError(500, None), Outcome.transient),
        (EmailRefusedError(503, None), Outcome.transient),
        (httpx.ReadTimeout("slow"), Outcome.transient),
        (httpx.ConnectError("down"), Outcome.transient),
        (RuntimeError("anything"), Outcome.transient),
    ],
)
def test_classify(exc: Exception, outcome: Outcome) -> None:
    assert classify(exc) is outcome


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class Fake:
    def __init__(self, *errors: Exception | None) -> None:
        self.errors = list(errors)
        self.calls = 0

    async def send(self, to: str, subject: str, body: str) -> None:
        self.calls += 1
        error = self.errors.pop(0) if self.errors else None
        if error is not None:
            raise error


def _failover(gmail: Fake, mailjet: Fake, clock: Clock) -> FailoverEmailSender:
    return FailoverEmailSender(
        [("gmail_script", gmail), ("mailjet", mailjet)], ProviderHealth(clock), clock
    )


async def test_a_full_gmail_hands_over_to_mailjet() -> None:
    clock = Clock()
    gmail, mailjet = Fake(EmailRefusedError(200, "daily_limit")), Fake()
    tries = await _failover(gmail, mailjet, clock).deliver("a@x.com", "S", "B")
    assert [(t.provider, t.outcome, t.error_code) for t in tries] == [
        ("gmail_script", Outcome.quota, "daily_limit"),
        ("mailjet", Outcome.sent, None),
    ]


async def test_a_bad_address_is_not_tried_elsewhere() -> None:
    gmail, mailjet = Fake(EmailRefusedError(200, "bad_address")), Fake()
    tries = await _failover(gmail, mailjet, Clock()).deliver("a@x.com", "S", "B")
    assert [t.outcome for t in tries] == [Outcome.permanent]
    assert mailjet.calls == 0


async def test_the_breaker_skips_a_failing_provider_for_five_minutes() -> None:
    clock = Clock()
    gmail = Fake(*[EmailRefusedError(500, None)] * 3)
    mailjet = Fake()
    sender = _failover(gmail, mailjet, clock)
    for _ in range(3):
        await sender.deliver("a@x.com", "S", "B")
    assert gmail.calls == 3
    tries = await sender.deliver("a@x.com", "S", "B")
    assert [t.provider for t in tries] == ["mailjet"] and gmail.calls == 3
    clock.now += timedelta(minutes=5)
    await sender.deliver("a@x.com", "S", "B")
    assert gmail.calls == 4


async def test_a_full_quota_skips_the_provider_until_midnight_utc() -> None:
    clock = Clock()
    gmail, mailjet = Fake(EmailRefusedError(200, "daily_limit")), Fake()
    sender = _failover(gmail, mailjet, clock)
    await sender.deliver("a@x.com", "S", "B")
    clock.now = datetime(2026, 12, 17, 23, 59, tzinfo=UTC)
    await sender.deliver("a@x.com", "S", "B")
    assert gmail.calls == 1
    assert sender.health.next_available_at() == datetime(2026, 12, 18, tzinfo=UTC)
    clock.now = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
    await sender.deliver("a@x.com", "S", "B")
    assert gmail.calls == 2


async def test_mailjet_alone_works() -> None:
    mailjet = Fake()
    sender = FailoverEmailSender([("mailjet", mailjet)], ProviderHealth())
    [t] = await sender.deliver("a@x.com", "S", "B")
    assert (t.provider, t.outcome) == ("mailjet", Outcome.sent)


async def test_the_direct_path_fails_over_and_raises_when_nobody_takes_it() -> None:
    clock = Clock()
    gmail, mailjet = Fake(EmailRefusedError(500, None)), Fake()
    sender = _failover(gmail, mailjet, clock)
    await sender.send("a@x.com", "Reset", "Code: 1")  # Mailjet took it
    assert mailjet.calls == 1
    broken = _failover(
        Fake(EmailRefusedError(500, None)), Fake(EmailRefusedError(500, None)), clock
    )
    with pytest.raises(EmailRefusedError):
        await broken.send("a@x.com", "Reset", "Code: 1")
    empty = FailoverEmailSender([], ProviderHealth())
    with pytest.raises(NoProviderError):
        await empty.send("a@x.com", "Reset", "Code: 1")


async def test_send_quietly_still_reports_a_failure() -> None:
    from app.core.email import Email

    sender = FailoverEmailSender(
        [("gmail_script", Fake(EmailRefusedError(500, None)))], ProviderHealth()
    )
    assert not await send_quietly(sender, Email("a@x.com", "Reset", "Code: 1"))
