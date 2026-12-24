"""Who is told when an admin ends a booking, or a suspension closes requests.

Emails go through notifications: the worker sends them, so each test drains it first."""

from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email import EmailRefusedError, FailoverEmailSender, ProviderHealth
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.notifications.models import DeliveryStatus, NotificationDelivery
from app.modules.notifications.service import NotificationService
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import User, UserRole
from tests.conftest import Drain
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

Outbox = list[tuple[str, str, str]]
S = BookingStatus
OWNER = "owner@nile.example.com"
MONA = "mona-login@example.com"


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    provider = await make_provider(db_session, email=OWNER)
    assert provider.provider_profile is not None
    provider.provider_profile.contact_email = "stranger@example.com"
    return provider


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(db_session, email=MONA)


@pytest.fixture
async def tour(db_session: AsyncSession, provider: User) -> Tour:
    return await make_tour(db_session, provider, status=TourStatus.published)


async def _book(
    session: AsyncSession, traveler: User, tour: Tour, status: S = S.pending, days: int = 7
) -> Booking:
    date = await make_tour_date(session, tour, days_from_now=days)
    return await make_booking(
        session,
        traveler,
        tour,
        date,
        status=status,
        contact_email="other-stranger@example.com",
    )


async def _suspend_account(client: AsyncClient, admin: User, user: User) -> Any:
    return await client.patch(
        f"/api/v1/admin/users/{user.id}/status",
        headers=auth_headers(admin),
        json={"status": "suspended", "reason": "Private note about fraud"},
    )


@pytest.mark.parametrize("status", [S.pending, S.accepted])
async def test_an_admins_cancellation_is_emailed_to_both_sides(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Outbox,
    drain: Drain,
    admin: User,
    traveler: User,
    tour: Tour,
    status: S,
) -> None:
    booking = await _book(db_session, traveler, tour, status)
    for expected in (200, 409):  # the second time there is nothing to tell
        r = await client.patch(
            f"/api/v1/admin/bookings/{booking.id}",
            headers=auth_headers(admin),
            json={"status": "cancelled", "reason": "Sandstorm"},
        )
        assert r.status_code == expected, r.text
        await drain()
    assert [to for to, _, _ in outbox] == [MONA, OWNER]
    for _, subject, text in outbox:
        assert "cancelled" in subject
        assert tour.title in text and "Reason: Sandstorm" in text
        # Neither side gets the other's contact details.
        assert "@" not in text and "+201000000" not in text and "Mona" not in text


async def test_one_email_that_cannot_be_sent_stops_nothing_else(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Outbox,
    drain: Drain,
    admin: User,
    traveler: User,
    tour: Tour,
) -> None:
    sent: Outbox = []

    class Picky:
        async def send(self, to: str, subject: str, body: str) -> None:
            if to == OWNER:
                raise EmailRefusedError(500, None)
            sent.append((to, subject, body))

    app.state.delivery_step.sender = FailoverEmailSender([("picky", Picky())], ProviderHealth())
    booking = await _book(db_session, traveler, tour)
    r = await client.patch(
        f"/api/v1/admin/bookings/{booking.id}",
        headers=auth_headers(admin),
        json={"status": "cancelled", "reason": "Sandstorm"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    await drain()
    assert [to for to, _, _ in sent] == [MONA]
    statuses = await db_session.scalars(
        select(NotificationDelivery.status).where(NotificationDelivery.address == OWNER)
    )
    assert list(statuses) == [DeliveryStatus.failed]  # and tried again later


async def test_completing_tells_only_the_traveler(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Outbox,
    drain: Drain,
    admin: User,
    traveler: User,
    tour: Tour,
) -> None:
    booking = await _book(db_session, traveler, tour, S.accepted, days=0)
    r = await client.patch(
        f"/api/v1/admin/bookings/{booking.id}",
        headers=auth_headers(admin),
        json={"status": "completed"},
    )
    assert r.status_code == 200, r.text
    await drain()
    assert [(to, subject) for to, subject, _ in outbox] == [(MONA, "How was your tour?")]


@pytest.mark.parametrize("through", ["provider", "account"])
async def test_travelers_hear_that_a_suspended_provider_cannot_answer(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Outbox,
    drain: Drain,
    admin: User,
    provider: User,
    traveler: User,
    tour: Tour,
    through: str,
) -> None:
    second = await make_user(db_session, email="second@example.com")
    await _book(db_session, traveler, tour)
    await _book(db_session, second, tour, days=8)
    await _book(db_session, await make_user(db_session), tour, S.accepted, days=9)  # stays
    if through == "account":
        r = await _suspend_account(client, admin, provider)
    else:
        assert provider.provider_profile is not None
        r = await client.post(
            f"/api/v1/admin/providers/{provider.provider_profile.id}/suspend",
            headers=auth_headers(admin),
        )
    assert r.status_code == 200, r.text
    await drain()
    assert sorted(to for to, _, _ in outbox) == [MONA, "second@example.com"]
    for _, subject, text in outbox:
        assert "not accepted" in subject
        assert "no longer available" in text and "fraud" not in text


async def test_providers_hear_that_a_suspended_traveler_will_not_come(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Outbox,
    drain: Drain,
    admin: User,
    traveler: User,
    tour: Tour,
) -> None:
    await _book(db_session, traveler, tour)
    await _book(db_session, traveler, tour, S.accepted, days=9)  # stays
    r = await _suspend_account(client, admin, traveler)
    assert r.status_code == 200, r.text
    await drain()
    [(to, subject, text)] = outbox  # the suspended traveler is not told
    assert to == OWNER and "cancelled" in subject
    assert "no longer available" in text and "fraud" not in text


async def test_closing_emails_have_the_same_daily_limit(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Outbox,
    drain: Drain,
    admin: User,
    traveler: User,
    tour: Tour,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state.settings, "notification_email_daily_cap", 2)
    for days in range(3, 7):
        await _book(db_session, traveler, tour, days=days)
    r = await _suspend_account(client, admin, traveler)
    assert r.status_code == 200, r.text
    await drain()
    assert len(outbox) == 2
    reasons = await db_session.scalars(
        select(NotificationDelivery.skip_reason).where(
            NotificationDelivery.status == DeliveryStatus.skipped
        )
    )
    assert list(reasons) == ["daily_cap", "daily_cap"]


async def test_one_traveler_cannot_use_up_the_emails_of_the_day(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Outbox,
    drain: Drain,
    admin: User,
    traveler: User,
    tour: Tour,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state.settings, "traveler_email_daily_cap", 2)
    someone = await make_user(db_session)
    for days, who in ((3, traveler), (4, traveler), (5, traveler), (6, someone)):
        booking = await _book(db_session, who, tour, days=days)
        r = await client.post(
            f"/api/v1/bookings/{booking.id}/cancel", headers=auth_headers(who), json={}
        )
        assert r.status_code == 200, r.text
        await drain()
    skipped = await db_session.scalars(
        select(NotificationDelivery.skip_reason).where(
            NotificationDelivery.status == DeliveryStatus.skipped
        )
    )
    first = len(outbox)
    assert set(skipped) == {"sender_cap"}
    # The other traveler's emails went out, and what an admin does is not limited.
    assert first > 2
    booking = await _book(db_session, traveler, tour, days=8)
    r = await client.patch(
        f"/api/v1/admin/bookings/{booking.id}",
        headers=auth_headers(admin),
        json={"status": "cancelled", "reason": "The boat is broken"},
    )
    assert r.status_code == 200, r.text
    await drain()
    assert len(outbox) == first + 2


async def test_a_suspension_stands_when_its_emails_cannot_be_written(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Outbox,
    drain: Drain,
    admin: User,
    traveler: User,
    tour: Tour,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(*_: object) -> None:
        raise RuntimeError("no template")

    monkeypatch.setattr(NotificationService, "ingest", broken)
    booking = await _book(db_session, traveler, tour)
    r = await _suspend_account(client, admin, traveler)
    assert r.status_code == 200, r.text
    await drain()
    assert outbox == []
    await db_session.refresh(booking)
    assert booking.status is S.cancelled
