"""A provider cancels a booking they accepted (cancellation design, "Who cancels")."""

import asyncio
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.gateway import RateLimiter
from app.modules.audit.models import AuditEvent
from app.modules.bookings import workflow
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.service import BookingService
from app.modules.catalog.models import Destination
from app.modules.providers.service import ProviderService
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import User, UserRole
from tests.conftest import Drain
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

S = BookingStatus
URL = "/api/v1/provider/bookings"
OWNER, MONA = "owner@nile.example.com", "mona@example.com"
REASON = "The boat is being repaired."


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session, email=OWNER)


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(db_session, email=MONA)


async def _booking(
    session: AsyncSession, traveler: User, provider: User, status: S = S.accepted, days: int = 7
) -> tuple[Booking, TourDate]:
    tour = await make_tour(session, provider, status=TourStatus.published)
    date = await make_tour_date(session, tour, days_from_now=days)
    return await make_booking(session, traveler, tour, date, status=status), date


async def _cancel(client: AsyncClient, user: User, booking: Booking, body: Any = None) -> Response:
    return await client.post(
        f"{URL}/{booking.id}/cancel",
        headers=auth_headers(user),
        json={"reason": REASON} if body is None else body,
    )


@pytest.mark.parametrize("before", [timedelta(days=7), timedelta(seconds=1)])
async def test_it_costs_the_traveler_nothing_until_the_start(
    client: AsyncClient,
    db_session: AsyncSession,
    traveler: User,
    provider: User,
    monkeypatch: pytest.MonkeyPatch,
    before: timedelta,
) -> None:
    booking, date = await _booking(db_session, traveler, provider)
    starts = date.starts_at
    monkeypatch.setattr(workflow, "utc_now", lambda: starts - before)
    r = await _cancel(client, provider, booking)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["status"], body["cancelled_by"]) == ("cancelled", "provider")
    assert (body["penalty_percent"], body["penalty_amount"]) == (0, "0.00")
    assert body["cancellation_reason"] == REASON
    assert datetime.fromisoformat(body["cancelled_at"]) == starts - before
    assert (body["contact_email"], body["contact_phone"]) == (None, None)

    date = await db_session.get_one(TourDate, date.id, populate_existing=True)
    tour = await db_session.get_one(Tour, booking.tour_id, populate_existing=True)
    assert (date.reserved_capacity, tour.booking_count) == (0, 0)
    stmt = select(AuditEvent).where(AuditEvent.entity_id == booking.id)
    entry = (await db_session.execute(stmt)).scalar_one()
    assert (entry.action, entry.actor_id) == ("booking.cancelled", provider.id)
    assert entry.changes == {"status": ["accepted", "cancelled"]}
    assert (entry.reason, entry.note) == (None, None)  # typed: not copied
    assert entry.metadata_ == {
        "cancelled_by": "provider",
        "penalty_percent": 0,
        "penalty_amount": "0.00",
    }


async def test_from_the_start_it_is_too_late(
    client: AsyncClient,
    db_session: AsyncSession,
    traveler: User,
    provider: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    booking, date = await _booking(db_session, traveler, provider)
    starts = date.starts_at
    monkeypatch.setattr(workflow, "utc_now", lambda: starts)
    r = await _cancel(client, provider, booking)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "CANCELLATION_WINDOW_CLOSED")
    assert (await db_session.get_one(Booking, booking.id)).status is S.accepted


@pytest.mark.parametrize("status", [s for s in S if s not in (S.accepted, S.awaiting_payment)])
async def test_only_an_accepted_booking(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, status: S
) -> None:
    """A waiting request is declined instead."""
    booking, _ = await _booking(db_session, traveler, provider, status)
    r = await _cancel(client, provider, booking)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "INVALID_STATE_TRANSITION")


async def test_an_accepted_booking_that_is_not_paid_yet(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User
) -> None:
    booking, date = await _booking(db_session, traveler, provider, S.awaiting_payment)
    r = await _cancel(client, provider, booking)
    assert (r.status_code, r.json()["status"]) == (200, "cancelled")
    await db_session.refresh(date)
    assert date.reserved_capacity == 0


@pytest.mark.parametrize(
    "body", [{}, {"reason": None}, {"reason": " "}, {"reason": "x" * 2001}, {"reason": "a\x00"}]
)
async def test_it_needs_a_reason(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, body: Any
) -> None:
    booking, _ = await _booking(db_session, traveler, provider)
    assert (await _cancel(client, provider, booking, body)).status_code == 422


async def test_only_ones_own_booking(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User
) -> None:
    booking, _ = await _booking(db_session, traveler, provider)
    assert (await _cancel(client, await make_provider(db_session), booking)).status_code == 404
    assert (await _cancel(client, traveler, booking)).status_code == 403


async def test_a_suspended_provider_leaves_it_to_an_admin(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User
) -> None:
    booking, _ = await _booking(db_session, traveler, provider)
    admin = await make_user(db_session, role=UserRole.admin)
    assert provider.provider_profile is not None
    await ProviderService(db_session).suspend(provider.provider_profile.id, admin, None)
    r = await _cancel(client, provider, booking)
    assert (r.status_code, r.json()["error"]["code"]) == (403, "PROVIDER_SUSPENDED")


async def test_a_provider_cannot_send_a_flood_of_emails(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    traveler: User,
    provider: User,
) -> None:
    app.state.rate_limiter = RateLimiter(enabled=True)
    booking, _ = await _booking(db_session, traveler, provider)
    codes = [(await _cancel(client, provider, booking)).status_code for _ in range(11)]
    assert codes == [200] + [409] * 9 + [429]


async def test_the_traveler_reads_who_why_and_where_to_look_next(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Any,
    drain: Drain,
    traveler: User,
    provider: User,
) -> None:
    booking, _ = await _booking(db_session, traveler, provider)
    tour = await db_session.get_one(Tour, booking.tour_id)
    destination = await db_session.get_one(Destination, tour.destination_id)
    assert (await _cancel(client, provider, booking)).status_code == 200
    await drain()
    [(to, subject, text)] = outbox  # the provider did it, so nobody tells them
    assert (to, subject) == (MONA, "Your booking was cancelled")
    assert "The provider cancelled your booking." in text
    assert f"Reason: {REASON}" in text
    assert "Penalty under the cancellation policy: none." in text
    assert f"/tours?destination={destination.slug}\n" in text
    r = await client.get("/api/v1/notifications", headers=auth_headers(traveler))
    [item] = r.json()["items"]
    assert item["title"] == "Your booking was cancelled"
    assert item["body"].startswith("The provider cancelled your booking of Luxor Day Tour")
    assert item["link"] == f"/account/bookings/{booking.id}"


async def test_both_sides_cancel_at_once(sessions: async_sessionmaker[AsyncSession]) -> None:
    async with sessions() as s:
        traveler, provider = await make_user(s), await make_provider(s)
        booking, date = await _booking(s, traveler, provider, days=1)  # within 24 hours: 100%
        await s.commit()

    async def act(side: str) -> str:
        async with sessions() as s:
            service = BookingService(s)
            try:
                if side == "traveler":
                    await service.cancel_own(traveler, booking.id, None, None, Decimal("100"))
                else:
                    await service.cancel_as_provider(provider, booking.id, REASON, None)
                return side
            except AppError as exc:
                return exc.code

    results = await asyncio.gather(act("traveler"), act("provider"))
    [winner] = [r for r in results if r != "INVALID_STATE_TRANSITION"]
    async with sessions() as s:
        saved = await s.get_one(Booking, booking.id)
        percent = 100 if winner == "traveler" else 0
        assert (saved.cancelled_by, saved.penalty_percent) == (winner, percent)
        assert (await s.get_one(TourDate, date.id)).reserved_capacity == 0
        assert (await s.get_one(Tour, booking.tour_id)).booking_count == 0


async def test_admins_list_bookings_by_who_cancelled(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    cancelled: dict[str, str] = {}
    for by in ("traveler", "provider", "admin", "system"):
        booking, _ = await _booking(db_session, traveler, provider, S.cancelled)
        booking.cancelled_by = by
        cancelled[by] = str(booking.id)
    await _booking(db_session, traveler, provider)
    await db_session.flush()
    for by, booking_id in cancelled.items():
        r = await client.get(
            "/api/v1/admin/bookings", headers=auth_headers(admin), params={"cancelled_by": by}
        )
        assert [item["id"] for item in r.json()["items"]] == [booking_id]
        assert r.json()["page"]["total"] == 1
    r = await client.get(
        "/api/v1/admin/bookings", headers=auth_headers(admin), params={"cancelled_by": "nobody"}
    )
    assert r.status_code == 422
