"""POST /internal/tick: the scheduled jobs (spec D§11)."""

import asyncio
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from uuid6 import uuid7

from app.core.alerts import Problem
from app.core.clock import utc_now
from app.core.outbox import OutboxEvent, OutboxStatus
from app.gateway import RateLimiter
from app.modules.bookings import closing
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.notifications.models import DeliveryStatus, NotificationDelivery
from app.modules.tours.models import TourStatus
from tests.factories import (
    make_booking,
    make_provider,
    make_suggestion,
    make_tour,
    make_tour_date,
    make_user,
)
from tests.integration.test_payments import World
from tests.payments import Payments

Sessions = async_sessionmaker[AsyncSession]
URL = "/internal/tick"
TOKEN = "t" * 40
NO_AUDIT = {
    "audit_ip_wiped": 0,
    "audit_sessions_deleted": 0,
    "audit_deleted": 0,
    "audit_sealed": 0,
}
NO_MEDIA = {
    "media_processed": 0,
    "media_deleted": 0,
    "media_reset": 0,
    "media_raw_swept": 0,
    "media_backfilled": 0,
    "media_backfill_left": 0,
}
# The totals of today are always computed. History and cleanup count what they changed.
ANALYTICS = {"analytics_rollup": 1, "analytics_history": 0, "analytics_cleanup": 0}
ALL_WELL = {"failed_items": {}, "skipped": []}
NO_HEAD = {"audit_head": {"seq": 0, "hash": None}}
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(autouse=True)
def not_monday(monkeypatch: pytest.MonkeyPatch) -> None:
    """The weekly media_reconcile adds its counts on Monday nights only."""
    monkeypatch.setattr("app.modules.jobs.router.reconcile_due", lambda _: False)


@pytest.fixture
def token(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    from pydantic import SecretStr

    monkeypatch.setattr(app.state.settings, "jobs_token", SecretStr(TOKEN))


async def _overdue(session: AsyncSession, email: str = "mona@example.com") -> Booking:
    provider = await make_provider(session)
    tour = await make_tour(session, provider, status=TourStatus.published)
    date = await make_tour_date(session, tour)
    traveler = await make_user(session, email=email)
    return await make_booking(
        session, traveler, tour, date, created_at=utc_now() - timedelta(hours=49)
    )


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}]
)
async def test_without_the_token_it_does_not_exist(
    client: AsyncClient, db_session: AsyncSession, token: None, headers: dict[str, str]
) -> None:
    booking = await _overdue(db_session)
    r = await client.post(URL, headers=headers)
    assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")
    await db_session.refresh(booking)
    assert booking.status is BookingStatus.pending


async def test_unset_token_means_no_tick(client: AsyncClient) -> None:
    r = await client.post(URL, headers=AUTH)
    assert r.status_code == 404


async def test_a_tick_expires_requests_and_sends_their_emails(
    client: AsyncClient, db_session: AsyncSession, token: None, outbox: Any
) -> None:
    booking = await _overdue(db_session)
    r = await client.post(URL, headers=AUTH)
    assert r.status_code == 200, r.text
    assert (
        r.json()
        == {
            "jobs": {
                "expire_bookings": 1,
                "complete_bookings": 0,
                "reminders": 0,
                "events": 1,
                "deliveries": 1,
                "retention": 0,
            }
            | NO_AUDIT
            | NO_MEDIA
            | ANALYTICS
            | {"analytics_history": 1}  # the tour's date is on offer
            | {"search_changed": 1}  # and the tour is new in the index
        }
        | NO_HEAD
        | ALL_WELL
    )
    await db_session.refresh(booking)
    assert booking.status is BookingStatus.expired
    [(to, subject, text)] = outbox
    assert to == "mona@example.com" and "expired" in subject
    assert "did not answer your booking request in time" in text


async def test_a_failing_job_does_not_stop_the_others(
    client: AsyncClient, token: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: Any) -> list[Any]:
        raise ConnectionError("asleep")

    monkeypatch.setattr("app.modules.jobs.router.close_unanswered", broken)
    r = await client.post(URL, headers=AUTH)
    assert (
        r.json()
        == {
            "jobs": {
                "expire_bookings": -1,
                "complete_bookings": 0,
                "reminders": 0,
                "events": 0,
                "deliveries": 0,
                "retention": 0,
            }
            | NO_AUDIT
            | NO_MEDIA
            | ANALYTICS
        }
        | NO_HEAD
        | ALL_WELL
    )


async def test_the_seventh_tick_in_a_minute_is_refused(
    app: FastAPI, client: AsyncClient, token: None
) -> None:
    app.state.rate_limiter = RateLimiter(enabled=True)
    for _ in range(6):
        assert (await client.post(URL, headers=AUTH)).status_code == 200
    r = await client.post(URL, headers=AUTH)
    assert (r.status_code, r.json()["error"]["code"]) == (429, "RATE_LIMITED")


async def test_two_ticks_at_once_do_everything_once(
    app: FastAPI, client: AsyncClient, sessions: Sessions, token: None, outbox: Any
) -> None:
    app.state.worker.sessions = sessions  # real connections, as in production
    async with sessions() as s:
        ids = [(await _overdue(s, f"t{i}@example.com")).id for i in range(4)]
        await s.commit()
    first, second = await asyncio.gather(
        client.post(URL, headers=AUTH), client.post(URL, headers=AUTH)
    )
    assert first.status_code == second.status_code == 200
    expired = first.json()["jobs"]["expire_bookings"] + second.json()["jobs"]["expire_bookings"]
    assert expired == 4
    async with sessions() as s:
        statuses = (await s.scalars(select(Booking.status).where(Booking.id.in_(ids)))).all()
        assert set(statuses) == {BookingStatus.expired}
        sent = (
            await s.scalars(
                select(NotificationDelivery.status).where(NotificationDelivery.address.is_not(None))
            )
        ).all()
    assert sent == [DeliveryStatus.sent] * 4
    assert sorted(Counter(to for to, _, _ in outbox).values()) == [1] * 4


async def test_a_tick_removes_old_events(
    client: AsyncClient, db_session: AsyncSession, token: None
) -> None:
    db_session.add(
        OutboxEvent(
            id=uuid7(),
            type="TourApproved",
            version=1,
            payload={},
            status=OutboxStatus.processed,
            processed_at=utc_now() - timedelta(days=31),
        )
    )
    await db_session.flush()
    assert (await client.post(URL, headers=AUTH)).json()["jobs"]["retention"] == 1
    assert (await db_session.scalars(select(OutboxEvent.id))).all() == []


async def test_the_weekly_reconcile_runs_when_due(
    client: AsyncClient, token: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.modules.jobs.router.reconcile_due", lambda _: True)
    r = await client.post(URL, headers=AUTH)
    jobs = r.json()["jobs"]
    assert (jobs["media_keys_checked"], jobs["media_orphans"]) == (0, 0)


async def test_with_payments_on_the_tick_looks_after_them(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, token: None
) -> None:
    app.state.payments = Payments().context
    provider, traveler = await make_provider(db_session), await make_user(db_session)
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    date = await make_tour_date(db_session, tour)
    booking = await make_booking(
        db_session,
        traveler,
        tour,
        date,
        status=BookingStatus.awaiting_payment,
        payment_due_at=utc_now() - timedelta(minutes=16),
    )
    jobs = (await client.post(URL, headers=AUTH)).json()["jobs"]
    assert (jobs["exchange_rate"], jobs["payment_timeouts"]) == (1, 1)
    await db_session.refresh(booking)
    assert booking.status is BookingStatus.expired


async def test_the_tick_returns_a_payment_whose_message_was_lost(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, token: None
) -> None:
    pay = Payments()
    app.state.payments = pay.context
    world = World(client, db_session, pay)
    await world.setup()
    booking = await world.waiting()
    assert (await world.call(booking)).status_code == 200
    r = await client.post(
        f"/api/v1/bookings/{booking.id}/cancel", headers=world.headers, json={"reason": "Ill"}
    )
    assert r.status_code == 200, r.text
    paid = pay.pay()  # on the page that was still open
    later = utc_now() + timedelta(hours=48)
    pay.context.clock = lambda: later
    jobs = (await client.post(URL, headers=AUTH)).json()["jobs"]
    assert (jobs["late_payments"], jobs["refunds_handled"]) == (1, 1)
    assert (await pay.gateway.get_transaction(paid.id)).refunded_minor == 500_000
    assert "late_payments" not in (await client.post(URL, headers=AUTH)).json()["jobs"]


# --- telling a person ----------------------------------------------------------------------------


@pytest.fixture
def owner(app: FastAPI, outbox: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """What the person gets who looks after the API."""
    app.state.error_alerts.to = "owner@example.com"
    return outbox


async def _broken(*_: Any, **__: Any) -> Any:
    raise ConnectionError("a secret detail")


async def test_a_failed_job_is_reported_once_a_day(
    app: FastAPI,
    client: AsyncClient,
    token: None,
    owner: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.modules.jobs.router.close_unanswered", _broken)
    await client.post(URL, headers=AUTH)
    [(to, _, text)] = owner
    assert to == "owner@example.com" and "expire_bookings" in text
    assert "secret" not in text

    app.state.error_alerts._quiet_until.clear()  # the server slept: the database remembers
    monkeypatch.setattr("app.modules.jobs.router.scan_reminders", _broken)
    await client.post(URL, headers=AUTH)
    assert len(owner) == 2  # only the new problem
    assert "reminders" in owner[1][2] and "expire_bookings" not in owner[1][2]
    await client.post(URL, headers=AUTH)
    assert len(owner) == 2


async def test_bookings_that_could_not_be_closed_are_reported(
    client: AsyncClient,
    db_session: AsyncSession,
    token: None,
    owner: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _overdue(db_session)
    monkeypatch.setattr(closing, "apply_action", _broken)
    answer = (await client.post(URL, headers=AUTH)).json()
    assert answer["jobs"]["expire_bookings"] == 0
    assert answer["failed_items"] == {"expire_bookings": 1}
    [(_, _, text)] = owner
    assert "expire_bookings could not handle 1 item." in text


async def test_an_alert_that_was_not_sent_is_tried_again(
    app: FastAPI, client: AsyncClient, token: None, owner: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.modules.jobs.router.close_unanswered", _broken)
    working = app.state.email_sender

    class Down:
        send = staticmethod(_broken)

    app.state.email_sender = Down()
    await client.post(URL, headers=AUTH)
    app.state.email_sender = working
    await client.post(URL, headers=AUTH)
    assert len(owner) == 1


async def test_without_a_database_the_alert_still_goes_out_once(app: FastAPI, owner: Any) -> None:
    def no_database() -> Any:
        raise ConnectionError

    app.state.error_alerts._sessions = no_database
    for _ in range(2):
        await app.state.error_alerts.background([Problem("worker_loop", "The worker failed.")])
    assert len(owner) == 1


async def test_a_problem_can_wait_until_it_happens_often(app: FastAPI, owner: Any) -> None:
    problem = Problem("retention:skipped", "Skipped 3 times.", after=3)
    for sent in (0, 0, 1, 1):
        await app.state.error_alerts.background([problem])
        assert len(owner) == sent


async def test_the_ledger_is_checked_once_a_day_and_again_after_a_failure(
    client: AsyncClient, token: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    results: list[Any] = [ConnectionError(), 2, 2]

    async def check(*_: Any) -> int:
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return int(result)

    monkeypatch.setattr("app.modules.jobs.router.check_ledger", check)

    async def tick() -> dict[str, int]:
        jobs: dict[str, int] = (await client.post(URL, headers=AUTH)).json()["jobs"]
        return jobs

    assert (await tick())["ledger"] == -1
    assert (await tick())["ledger_wrong"] == 2
    assert "ledger_wrong" not in await tick()
    assert len(results) == 1


async def test_a_tick_corrects_the_from_prices(
    client: AsyncClient, db_session: AsyncSession, token: None
) -> None:
    tour = await make_tour(
        db_session,
        await make_provider(db_session),
        status=TourStatus.published,
        from_price=Decimal("40.00"),
    )
    assert (await client.post(URL, headers=AUTH)).json()["jobs"]["from_prices"] == 1
    await db_session.refresh(tour)
    assert tour.from_price == 50
    assert "from_prices" not in (await client.post(URL, headers=AUTH)).json()["jobs"]


async def test_a_tick_ends_price_suggestions(
    client: AsyncClient, db_session: AsyncSession, token: None
) -> None:
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    found = await make_suggestion(db_session, await make_tour_date(db_session, tour), provider)
    assert "price_suggestions" not in (await client.post(URL, headers=AUTH)).json()["jobs"]
    found.expires_at = utc_now()
    await db_session.flush()
    assert (await client.post(URL, headers=AUTH)).json()["jobs"]["price_suggestions"] == 1
    await db_session.refresh(found)
    assert found.status == "expired"


def _runs(app: FastAPI, outcome: str) -> float | None:
    found: float | None = app.state.metrics.registry.get_sample_value(
        "tick_runs_total", {"outcome": outcome}
    )
    return found


def _database_down(app: FastAPI) -> Sessions:
    engine = create_async_engine("postgresql+asyncpg://nobody@127.0.0.1:1/none")
    app.state.worker.sessions = async_sessionmaker(engine)
    return app.state.worker.sessions


async def test_a_run_without_a_database_counts_as_failed(
    app: FastAPI, client: AsyncClient, token: None
) -> None:
    _database_down(app)  # a few jobs have nothing to do and succeed even so
    assert (await client.post(URL, headers=AUTH)).status_code == 200
    assert (_runs(app, "ok"), _runs(app, "partial"), _runs(app, "failed")) == (0, 0, 1)


async def test_a_run_that_cannot_check_its_api_key_counts_as_failed(
    app: FastAPI, client: AsyncClient
) -> None:
    app.state.gateway.authenticator.keys.sessions = _database_down(app)
    key = "tpm_test_" + "a" * 8 + "_" + "b" * 43
    r = await client.post(URL, headers={"X-API-Key": key})
    assert r.status_code >= 500
    assert _runs(app, "failed") == 1


async def test_a_refused_call_is_no_run(app: FastAPI, client: AsyncClient, token: None) -> None:
    assert (await client.post(URL, headers={"Authorization": "Bearer no"})).status_code == 404
    assert _runs(app, "failed") == 0


async def test_a_run_is_measured(app: FastAPI, client: AsyncClient, token: None) -> None:
    assert (await client.post(URL, headers=AUTH)).status_code == 200
    metrics = app.state.metrics.registry
    assert metrics.get_sample_value("tick_runs_total", {"outcome": "ok"}) == 1
    labels = {"task": "expire_bookings", "outcome": "ok"}
    assert metrics.get_sample_value("job_results_total", labels) == 1


async def test_a_run_is_counted_once_when_reporting_it_fails(
    app: FastAPI, client: AsyncClient, token: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def slow(_: object) -> None:
        raise TimeoutError

    monkeypatch.setattr(app.state.error_alerts, "background", slow)
    await client.post(URL, headers=AUTH)
    assert _runs(app, "ok") == 1
    assert _runs(app, "failed") == 0
