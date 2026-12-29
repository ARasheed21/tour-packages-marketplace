from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import event, update
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.contracts.events import Recipient, TourApprovedData
from app.core import alerts
from app.core.clock import utc_now
from app.core.config import get_settings
from app.core.email import EmailRefusedError, FailoverEmailSender, ProviderHealth
from app.core.outbox import MAX_EVENT_ATTEMPTS, OutboxEvent, publish
from app.main import create_app
from tests.conftest import Drain


async def test_metrics_count_requests_by_route(client: AsyncClient) -> None:
    for tour_id in ("7", "8"):
        await client.get(f"/api/v1/tours/{tour_id}")
    await client.get("/no/such/page")
    await client.request("BREW", "/health")
    text = (await client.get("/metrics")).text
    labels = 'method="GET",route="/api/v1/tours/{tour_id}",status="422"'
    assert f"http_requests_total{{{labels}}} 2.0" in text
    assert 'http_requests_total{method="GET",route="unmatched",status="404"} 1.0' in text
    assert "http_request_duration_seconds_bucket" in text
    # Made-up methods and paths must not create new time series.
    assert "BREW" not in text and "/no/such/page" not in text
    assert "/metrics" not in (await client.get("/openapi.json")).text


@pytest.mark.parametrize("environment", ["staging", "production"])
async def test_metrics_are_private_when_hosted(environment: str) -> None:
    async def get(token: str | None, **headers: str) -> int:
        settings = get_settings().model_copy(
            update={
                "environment": environment,
                "metrics_token": SecretStr(token) if token else None,
            }
        )
        transport = ASGITransport(app=create_app(settings))
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            return (await c.get("/metrics", headers=headers)).status_code

    assert await get(None) == 404
    assert await get("s3cret") == 401
    assert await get("s3cret", Authorization="Bearer wrong") == 401
    assert await get("s3cret", Authorization="Bearer s3cret") == 200


async def test_routes_are_known_behind_a_proxy() -> None:
    settings = get_settings().model_copy(update={"client_ip_header": "cf-connecting-ip"})
    transport = ASGITransport(app=create_app(settings))
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        await c.get("/health", headers={"cf-connecting-ip": "203.0.113.7"})
        text = (await c.get("/metrics")).text
    assert 'http_requests_total{method="GET",route="/health",status="200"} 1.0' in text


# --- notifications ---------------------------------------------------------------


async def _approve(session: AsyncSession, email: str = "owner@example.com") -> None:
    """An event that becomes one email."""
    provider = Recipient(user_id=uuid7(), email=email, name="Nile Tours")
    data = TourApprovedData(tour_id=uuid7(), tour_title="Alps", provider=provider)
    await publish(session, data, actor_id=None)
    await session.commit()


async def test_a_drain_updates_the_queue_gauges(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, drain: Drain, outbox: Any
) -> None:
    await _approve(db_session)
    await drain()
    text = (await client.get("/metrics")).text
    assert 'outbox_events_total{outcome="processed",type="TourApproved"} 1.0' in text
    for status in ("pending", "sending", "failed", "dead"):
        assert f'notifications_queue_depth{{status="{status}"}} 0.0' in text
    assert "outbox_oldest_pending_timestamp_seconds 0.0" in text
    assert 'outbox_event_age_seconds_bucket{le="300.0"} 1.0' in text

    app.state.delivery_step.sender.senders.clear()  # nobody takes the next one
    await _approve(db_session)
    created = utc_now() - timedelta(minutes=10)
    db_session.add(  # fails, and waits for its next try
        OutboxEvent(
            id=uuid7(),
            type="TourApproved",
            version=1,
            payload={"not": "an envelope"},
            created_at=created,
        )
    )
    await db_session.commit()
    await drain()
    text = (await client.get("/metrics")).text
    assert 'notifications_queue_depth{status="pending"} 1.0' in text
    assert 'outbox_events_total{outcome="failed",type="TourApproved"} 1.0' in text
    oldest = "outbox_oldest_pending_timestamp_seconds"
    assert app.state.metrics.registry.get_sample_value(oldest) == created.timestamp()


@pytest.mark.parametrize("worker", ["inline", "off"])
async def test_a_published_event_shows_before_the_worker_runs(
    worker: str, db_session: AsyncSession
) -> None:
    app = create_app(get_settings().model_copy(update={"notifications_worker": worker}))
    before = utc_now().timestamp()
    await _approve(db_session)
    oldest = app.state.metrics.registry.get_sample_value("outbox_oldest_pending_timestamp_seconds")
    if worker == "inline":
        assert before <= oldest <= utc_now().timestamp()
    else:  # another process handles it, and would never tell this one
        assert oldest == 0


async def test_monitoring_does_not_ask_the_database(app: FastAPI, client: AsyncClient) -> None:
    """Asked every minute, it would never sleep, and its free hours would run out."""
    asked: list[str] = []

    def note(*args: Any) -> None:
        asked.append(args[2])

    async def connect(*_: Any) -> None:
        asked.append("a session")
        raise ConnectionError

    app.state.gateway.blocks.source.sessions = connect
    event.listen(app.state.engine.sync_engine, "before_cursor_execute", note)
    for path in ("/health", "/metrics"):
        assert (await client.get(path)).status_code == 200
    assert asked == []


async def test_dead_and_made_up_events_are_counted(
    client: AsyncClient, db_session: AsyncSession, drain: Drain
) -> None:
    db_session.add(OutboxEvent(id=uuid7(), type="Made up", version=1, payload={}))
    await db_session.commit()
    for _ in range(MAX_EVENT_ATTEMPTS):
        await db_session.execute(
            update(OutboxEvent).values(available_at=utc_now() - timedelta(seconds=1))
        )
        await db_session.commit()
        await drain()
    text = (await client.get("/metrics")).text
    assert 'outbox_events_total{outcome="dead",type="other"} 1.0' in text
    assert "outbox_event_age_seconds_count 1.0" in text  # only once it was given up
    assert "Made up" not in text


async def test_a_broken_gauge_does_not_stop_the_worker(
    app: FastAPI, db_session: AsyncSession, drain: Drain, outbox: Any
) -> None:
    async def broken(_: Any) -> None:
        raise ConnectionError("asleep")

    app.state.worker.after_drain = broken
    await _approve(db_session)
    assert (await drain())["deliveries"] == 1


class _Refusing:
    """Refuses everyone but the address that gets the alerts."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to: str, subject: str, body: str) -> None:
        if to != "alerts@example.com":
            raise EmailRefusedError(400, "bad_address")
        self.sent.append((to, subject, body))


@pytest.fixture
def refusing(app: FastAPI) -> _Refusing:
    sender = _Refusing()
    failover = FailoverEmailSender([("fake", sender)], ProviderHealth())
    app.state.email_sender = app.state.delivery_step.sender = failover
    return sender


async def test_dead_deliveries_alert_once_an_hour(
    app: FastAPI,
    db_session: AsyncSession,
    drain: Drain,
    refusing: _Refusing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app.state.error_alerts.to = "alerts@example.com"
    await _approve(db_session, "mona@example.com")
    await _approve(db_session, "sara@example.com")
    await drain()
    [(_, subject, text)] = refusing.sent
    assert subject == "Notification emails are failing"
    assert text.startswith("2 emails") and "mona" not in text
    await _approve(db_session)
    await drain()
    assert len(refusing.sent) == 1
    later = alerts.time.monotonic() + alerts.COOLDOWN_SECONDS + 1
    monkeypatch.setattr(alerts.time, "monotonic", lambda: later)
    await _approve(db_session)
    await drain()
    assert len(refusing.sent) == 2


async def test_an_api_error_does_not_hide_failing_deliveries(
    app_with_boom_route: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    refusing: _Refusing,
) -> None:
    app_with_boom_route.state.error_alerts.to = "alerts@example.com"
    await client.get("/_test/boom")
    await _approve(db_session)
    await drain()
    assert len(refusing.sent) == 2


async def test_no_alert_without_an_address(
    db_session: AsyncSession, drain: Drain, refusing: _Refusing
) -> None:
    await _approve(db_session)
    await drain()
    assert refusing.sent == []


async def test_visitors_cannot_make_many_series(app: FastAPI, client: AsyncClient) -> None:
    """Grafana's free plan stops at 10,000. Every method on every address, without an account."""
    app.state.rate_limiter.enabled = False
    paths = [path.replace("{", "").replace("}", "") for path in app.openapi()["paths"]]
    for path in paths:
        for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "BREW"):
            await client.request(method, path)
    text = (await client.get("/metrics")).text
    assert len([line for line in text.splitlines() if not line.startswith("#")]) < 5_000
    assert 'route="unmatched",status="405"' in text
