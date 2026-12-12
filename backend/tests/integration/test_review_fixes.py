"""Emails about bookings, error alerts, ended access tokens, audit events and newer limits."""

from typing import Any

import pytest
from fastapi import BackgroundTasks, FastAPI
from httpx import AsyncClient
from limits import parse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import alerts, rate_limit
from app.core.alerts import ErrorAlerts
from app.core.rate_limit import RateLimiter
from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import User, UserRole
from tests.factories import (
    DEFAULT_PASSWORD,
    make_booking,
    make_provider,
    make_tour,
    make_tour_date,
    make_user,
)
from tests.helpers import auth_headers, image_bytes

Outbox = list[tuple[str, str, str]]
NEW_PASSWORD = "N3w-Passw0rd!"


async def _events(session: AsyncSession, user: User) -> list[tuple[str, Any]]:
    stmt = select(AuditEvent).where(AuditEvent.actor_id == user.id).order_by(AuditEvent.id)
    return [(e.action, e.metadata_) for e in (await session.execute(stmt)).scalars()]


# --- emails about bookings -------------------------------------------------------


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    provider = await make_provider(db_session, email="owner@nile.example.com")
    assert provider.provider_profile is not None
    provider.provider_profile.contact_email = "stranger@example.com"
    return provider


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(db_session, email="mona@example.com")


@pytest.fixture
async def tour(db_session: AsyncSession, provider: User) -> Tour:
    return await make_tour(db_session, provider, status=TourStatus.published)


@pytest.fixture
async def date(db_session: AsyncSession, tour: Tour) -> TourDate:
    return await make_tour_date(db_session, tour)


async def test_a_request_is_emailed_to_the_provider_once(
    client: AsyncClient, outbox: Outbox, traveler: User, tour: Tour, date: TourDate
) -> None:
    body = {
        "tour_id": str(tour.id),
        "tour_date_id": str(date.id),
        "number_of_travelers": 3,
        "contact_name": "Mona Adel",
        "contact_email": "other-stranger@example.com",
        "contact_phone": "+201000000",
    }
    headers = auth_headers(traveler) | {"Idempotency-Key": "one"}
    for _ in range(2):  # a repeated request is the same booking
        r = await client.post("/api/v1/bookings", headers=headers, json=body)
        assert r.status_code == 201, r.text
    [(to, subject, text)] = outbox
    assert (to, subject) == ("owner@nile.example.com", "New booking request")
    assert tour.title in text and "Travelers: 3" in text
    # Contact details are only shared by accepting.
    assert "+201000000" not in text and "Mona" not in text and "@" not in text


async def test_a_refused_request_sends_nothing(
    client: AsyncClient, outbox: Outbox, traveler: User, tour: Tour, date: TourDate
) -> None:
    body = {
        "tour_id": str(tour.id),
        "tour_date_id": str(date.id),
        "number_of_travelers": 11,
        "contact_name": "Mona Adel",
        "contact_email": "mona@example.com",
        "contact_phone": "+201000000",
    }
    r = await client.post("/api/v1/bookings", headers=auth_headers(traveler), json=body)
    assert r.status_code == 422
    assert outbox == []


@pytest.mark.parametrize(
    ("action", "word"), [("accept", "was accepted"), ("reject", "was not accepted")]
)
async def test_an_answer_is_emailed_to_the_traveler(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Outbox,
    provider: User,
    traveler: User,
    tour: Tour,
    date: TourDate,
    action: str,
    word: str,
) -> None:
    booking: Booking = await make_booking(
        db_session, traveler, tour, date, contact_email="other-stranger@example.com"
    )
    url = f"/api/v1/provider/bookings/{booking.id}/{action}"
    headers = auth_headers(provider)
    r = await client.post(url, headers=headers, json={"note": "Meet at the gate."})
    assert r.status_code == 200, r.text
    r = await client.post(url, headers=headers, json={"note": "Again"})
    assert r.status_code == 409
    [(to, subject, text)] = outbox
    assert to == "mona@example.com"
    assert word in subject and "Meet at the gate." in text


async def test_booking_emails_have_a_daily_limit(
    app: FastAPI,
    client: AsyncClient,
    outbox: Outbox,
    traveler: User,
    tour: Tour,
    date: TourDate,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rate_limit, "BOOKING_EMAILS", parse("2/day"))
    app.state.rate_limiter = RateLimiter(enabled=True)
    headers = auth_headers(traveler)
    for _ in range(4):  # requesting and cancelling over and over
        body = {
            "tour_id": str(tour.id),
            "tour_date_id": str(date.id),
            "number_of_travelers": 1,
            "contact_name": "Mona Adel",
            "contact_email": "mona@example.com",
            "contact_phone": "+201000000",
        }
        r = await client.post("/api/v1/bookings", headers=headers, json=body)
        assert r.status_code == 201  # the booking itself always goes through
        r = await client.post(f"/api/v1/bookings/{r.json()['id']}/cancel", headers=headers)
        assert r.status_code == 200
    assert len(outbox) == 2


async def test_sending_holds_no_database_connection(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    provider: User,
    traveler: User,
    tour: Tour,
    date: TourDate,
) -> None:
    busy: list[bool] = []

    class Sender:
        async def send(self, *_: str) -> None:
            busy.append(db_session.in_transaction())

    app.state.email_sender = Sender()
    booking = await make_booking(db_session, traveler, tour, date)
    url = f"/api/v1/provider/bookings/{booking.id}/accept"
    assert (await client.post(url, headers=auth_headers(provider))).status_code == 200
    assert busy == [False]


# --- error alerts ----------------------------------------------------------------


async def test_an_unexpected_error_is_emailed_once_an_hour(
    app_with_boom_route: FastAPI,
    client: AsyncClient,
    outbox: Outbox,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_with_boom_route.state.error_alerts.to = "owner@example.com"
    first = await client.get("/_test/boom")
    await client.get("/_test/boom")
    assert first.status_code == 500
    [(to, _, text)] = outbox
    assert to == "owner@example.com"
    assert "RuntimeError in GET /_test/boom" in text
    assert first.json()["error"]["request_id"] in text
    assert "secret internal detail" not in text

    later = alerts.time.monotonic() + alerts.COOLDOWN_SECONDS + 1
    monkeypatch.setattr(alerts.time, "monotonic", lambda: later)
    await client.get("/_test/boom")
    assert len(outbox) == 2


async def test_no_alert_without_an_address_or_for_expected_errors(
    app_with_boom_route: FastAPI, client: AsyncClient, outbox: Outbox
) -> None:
    await client.get("/_test/boom")
    alerting: ErrorAlerts = app_with_boom_route.state.error_alerts
    alerting.to = "owner@example.com"
    await client.get("/api/v1/me")
    assert outbox == []


async def test_a_failed_alert_is_tried_again_sooner(
    app_with_boom_route: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    tries: list[str] = []

    class Broken:
        async def send(self, to: str, *_: str) -> None:
            tries.append(to)
            raise TimeoutError

    app_with_boom_route.state.email_sender = Broken()
    app_with_boom_route.state.error_alerts.to = "owner@example.com"
    await client.get("/_test/boom")
    await client.get("/_test/boom")
    assert len(tries) == 1
    later = alerts.time.monotonic() + alerts.RETRY_SECONDS + 1
    monkeypatch.setattr(alerts.time, "monotonic", lambda: later)
    await client.get("/_test/boom")
    assert len(tries) == 2


async def test_an_error_after_the_response_is_reported_too(
    app: FastAPI, client: AsyncClient, outbox: Outbox
) -> None:
    @app.get("/_test/late")
    async def late(tasks: BackgroundTasks) -> None:
        async def fail() -> None:
            raise RuntimeError("too late")

        tasks.add_task(fail)

    app.state.error_alerts.to = "owner@example.com"
    assert (await client.get("/_test/late")).status_code == 200
    [(_, _, text)] = outbox
    assert "RuntimeError in GET /_test/late" in text


# --- access tokens end with the session --------------------------------------------


async def test_a_new_password_ends_access_tokens_at_once(
    client: AsyncClient, db_session: AsyncSession, outbox: Outbox
) -> None:
    user = await make_user(db_session, email="sara@example.com")
    other = auth_headers(await make_user(db_session))

    async def log_in(password: str) -> dict[str, str]:
        r = await client.post(
            "/api/v1/auth/login", json={"email": "sara@example.com", "password": password}
        )
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    async def status(headers: dict[str, str]) -> int:
        return (await client.get("/api/v1/me", headers=headers)).status_code

    old = await log_in(DEFAULT_PASSWORD)
    assert await status(old) == 200
    await client.post("/api/v1/auth/forgot-password", json={"email": "sara@example.com"})
    code = outbox[-1][2].rsplit(" ", 1)[-1]
    r = await client.post(
        "/api/v1/auth/reset-password", json={"token": code, "new_password": NEW_PASSWORD}
    )
    assert r.status_code == 204
    assert await status(old) == 401
    assert await status(await log_in(NEW_PASSWORD)) == 200
    assert await status(other) == 200
    assert await _events(db_session, user) == [
        ("user.logged_in", None),
        ("user.password_reset", None),
        ("user.logged_in", None),
    ]


async def test_a_token_from_before_a_suspension_stays_dead(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    user = await make_user(db_session)
    old = auth_headers(user)
    url = f"/api/v1/admin/users/{user.id}/status"
    for body in ({"status": "suspended", "reason": "Spam"}, {"status": "active"}):
        r = await client.patch(url, headers=auth_headers(admin), json=body)
        assert r.status_code == 200, r.text
    r = await client.get("/api/v1/me", headers=old)
    assert (r.status_code, r.json()["error"]["code"]) == (401, "UNAUTHENTICATED")
    assert (await client.get("/api/v1/me", headers=auth_headers(user))).status_code == 200


# --- audit events ------------------------------------------------------------------


async def test_profile_changes_are_audited(client: AsyncClient, db_session: AsyncSession) -> None:
    provider = await make_provider(db_session, business_name="Nile Tours")
    for body in (
        {"business_name": "Red Sea Divers", "phone": "+20111"},
        {"phone": "+20111"},  # no change, so nothing to record
        {"phone": "+20222"},
    ):
        r = await client.patch(
            "/api/v1/provider/profile", headers=auth_headers(provider), json=body
        )
        assert r.status_code == 200, r.text
    assert await _events(db_session, provider) == [
        (
            "provider.profile_updated",
            {
                "fields": ["business_name", "phone"],
                "business_name": {"from": "Nile Tours", "to": "Red Sea Divers"},
            },
        ),
        ("provider.profile_updated", {"fields": ["phone"]}),
    ]


# --- limits ------------------------------------------------------------------------


async def test_search_is_limited_per_address(app: FastAPI, client: AsyncClient) -> None:
    app.state.rate_limiter = RateLimiter(enabled=True)
    codes = [(await client.get("/api/v1/tours")).status_code for _ in range(121)]
    assert codes == [200] * 120 + [429]


async def test_uploads_are_limited_per_user(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession
) -> None:
    app.state.rate_limiter = RateLimiter(enabled=True)
    first, second = await make_provider(db_session), await make_provider(db_session)
    tours = {p.id: await make_tour(db_session, p, with_image=False) for p in (first, second)}

    async def upload(user: User) -> int:
        r = await client.post(
            f"/api/v1/provider/tours/{tours[user.id].id}/images",
            headers=auth_headers(user),
            files={"file": ("a.jpg", image_bytes(), "image/jpeg")},
        )
        return r.status_code

    codes = [await upload(first) for _ in range(21)]
    assert codes == [201] * 10 + [409] * 10 + [429]
    assert await upload(second) == 201
