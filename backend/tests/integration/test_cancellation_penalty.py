"""What cancelling costs, who may do it until when, and what is recorded."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ConflictError
from app.modules.audit.models import AuditEvent
from app.modules.bookings import schemas, workflow
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.service import BookingService
from app.modules.tours.models import TourDate, TourStatus
from app.modules.users.models import User, UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers
from tests.integration.test_cancellation_policy import make_policy

S = BookingStatus
MINE = "/api/v1/bookings"
WEEK, DAY, SECOND = timedelta(days=7), timedelta(days=1), timedelta(seconds=1)

Clock = Callable[[datetime], None]


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    def set_to(moment: datetime) -> None:
        monkeypatch.setattr(workflow, "utc_now", lambda: moment)
        monkeypatch.setattr(schemas, "utc_now", lambda: moment)

    return set_to


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(db_session)


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


async def _booking(
    session: AsyncSession, traveler: User, provider: User, status: S = S.accepted, **fields: Any
) -> tuple[Booking, datetime]:
    """Two places at $33.33 under Moderate: free for 7 days, then 50%, on the last day all."""
    policy = await make_policy(session, "Moderate", (168, 0), (24, 50), (0, 100))
    tour = await make_tour(
        session,
        provider,
        status=TourStatus.published,
        price_per_person=Decimal("33.33"),
        cancellation_policy_id=policy.id,
    )
    date = await make_tour_date(session, tour, days_from_now=30)
    booking = await make_booking(session, traveler, tour, date, status=status, travelers=1)
    for name, value in fields.items():
        setattr(booking, name, value)
    await session.flush()
    return booking, date.starts_at


async def _cancel(client: AsyncClient, user: User, booking: Booking, **body: Any) -> Response:
    return await client.post(f"{MINE}/{booking.id}/cancel", headers=auth_headers(user), json=body)


def _recorded(body: dict[str, Any]) -> tuple[Any, Any, Any]:
    return body["cancelled_by"], body["penalty_percent"], body["penalty_amount"]


@pytest.mark.parametrize(
    ("before", "percent", "amount", "until"),
    [
        (WEEK, 0, "0.00", WEEK),
        (WEEK - SECOND, 50, "16.67", DAY),
        (DAY, 50, "16.67", DAY),
        (DAY - SECOND, 100, "33.33", None),
        (SECOND, 100, "33.33", None),
    ],
)
async def test_the_penalty_shown_is_the_penalty_recorded(
    client: AsyncClient,
    db_session: AsyncSession,
    traveler: User,
    provider: User,
    clock: Clock,
    before: timedelta,
    percent: int,
    amount: str,
    until: timedelta | None,
) -> None:
    booking, starts = await _booking(db_session, traveler, provider)
    clock(starts - before)
    shown = (await client.get(f"{MINE}/{booking.id}", headers=auth_headers(traveler))).json()
    now = shown["cancellation_now"]
    assert (now["penalty_percent"], now["penalty_amount"]) == (percent, amount)
    applies = now["applies_until"]
    assert (applies and datetime.fromisoformat(applies)) == (until and starts - until)

    r = await _cancel(client, traveler, booking, reason="Ill", confirmed_penalty=amount)
    assert r.status_code == 200, r.text
    assert _recorded(r.json()) == ("traveler", percent, amount)
    assert r.json()["cancellation_now"] is None
    date = await db_session.get_one(TourDate, booking.tour_date_id, populate_existing=True)
    assert date.reserved_capacity == 0  # a late cancellation frees the place too
    stmt = select(AuditEvent).where(AuditEvent.entity_id == booking.id)
    entry = (await db_session.execute(stmt)).scalar_one()
    assert entry.metadata_ == {
        "cancelled_by": "traveler",
        "penalty_percent": percent,
        "penalty_amount": amount,
    }
    for user, url in ((provider, "/api/v1/provider/bookings"),):
        seen = (await client.get(f"{url}/{booking.id}", headers=auth_headers(user))).json()
        assert _recorded(seen) == ("traveler", percent, amount)


@pytest.mark.parametrize(
    ("before", "confirmed", "due"),
    [
        (DAY, {}, (50, "16.67")),  # an old page that knows nothing about penalties
        (DAY, {"confirmed_penalty": "0"}, (50, "16.67")),
        (DAY - SECOND, {"confirmed_penalty": "16.67"}, (100, "33.33")),
        (WEEK, {"confirmed_penalty": "16.67"}, (0, "0.00")),  # cheaper: they see that first
    ],
)
async def test_nobody_pays_a_penalty_they_did_not_see(
    client: AsyncClient,
    db_session: AsyncSession,
    traveler: User,
    provider: User,
    clock: Clock,
    before: timedelta,
    confirmed: dict[str, str],
    due: tuple[int, str],
) -> None:
    booking, starts = await _booking(db_session, traveler, provider)
    clock(starts - before)
    r = await _cancel(client, traveler, booking, **confirmed)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "CANCELLATION_PENALTY_CHANGED")
    assert r.json()["error"]["details"] == {"penalty_percent": due[0], "penalty_amount": due[1]}
    r = await client.get(f"{MINE}/{booking.id}", headers=auth_headers(traveler))
    assert (r.json()["status"], *_recorded(r.json())) == ("accepted", None, None, None)


@pytest.mark.parametrize("bad", ["-1", "1.234", "NaN", "Infinity", None, "a lot"])
async def test_a_confirmed_penalty_is_an_amount(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, bad: Any
) -> None:
    booking, _ = await _booking(db_session, traveler, provider)
    assert (await _cancel(client, traveler, booking, confirmed_penalty=bad)).status_code == 422


async def test_a_waiting_request_is_always_free(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, clock: Clock
) -> None:
    booking, starts = await _booking(db_session, traveler, provider, S.pending)
    clock(starts - SECOND)
    r = await _cancel(client, traveler, booking)
    assert (r.status_code, *_recorded(r.json())) == (200, "traveler", 0, "0.00")


async def test_a_request_accepted_while_the_window_was_open(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, clock: Clock
) -> None:
    booking, starts = await _booking(db_session, traveler, provider, S.pending)
    clock(starts - DAY)
    shown = (await client.get(f"{MINE}/{booking.id}", headers=auth_headers(traveler))).json()
    amount = shown["cancellation_now"]["penalty_amount"]
    assert (amount, shown["cancellation_now"]["applies_until"]) == ("0.00", None)
    r = await client.post(
        f"/api/v1/provider/bookings/{booking.id}/accept", headers=auth_headers(provider)
    )
    assert r.status_code == 200
    r = await _cancel(client, traveler, booking, confirmed_penalty=amount)
    assert r.json()["error"]["code"] == "CANCELLATION_PENALTY_CHANGED"


async def test_from_the_start_it_is_too_late(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, clock: Clock
) -> None:
    booking, starts = await _booking(db_session, traveler, provider, free_cancellation=True)
    clock(starts)
    shown = (await client.get(f"{MINE}/{booking.id}", headers=auth_headers(traveler))).json()
    assert shown["cancellation_now"] is None
    r = await _cancel(client, traveler, booking, confirmed_penalty="33.33")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "CANCELLATION_WINDOW_CLOSED")


async def test_a_moved_start_makes_it_free_until_the_new_start(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, clock: Clock
) -> None:
    booking, starts = await _booking(db_session, traveler, provider, free_cancellation=True)
    clock(starts - SECOND)
    shown = (await client.get(f"{MINE}/{booking.id}", headers=auth_headers(traveler))).json()
    assert shown["cancellation_now"] == {
        "penalty_percent": 0,
        "penalty_amount": "0.00",
        "applies_until": None,
    }
    assert datetime.fromisoformat(shown["cancellation_deadline"]) == starts
    r = await _cancel(client, traveler, booking)
    assert (r.status_code, *_recorded(r.json())) == (200, "traveler", 0, "0.00")


async def test_an_open_booking_without_terms_is_flexible(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, clock: Clock
) -> None:
    """The version before the policies can make one while this one starts."""
    booking, starts = await _booking(db_session, traveler, provider, cancellation_terms=None)
    clock(starts - DAY + SECOND)
    r = await _cancel(client, traveler, booking)
    assert r.json()["error"]["details"] == {"penalty_percent": 100, "penalty_amount": "33.33"}
    clock(starts - DAY)
    assert (await _cancel(client, traveler, booking)).json()["penalty_percent"] == 0


@pytest.mark.parametrize("days_late", [-1, 1])
async def test_an_admin_cancels_without_a_penalty(
    client: AsyncClient,
    db_session: AsyncSession,
    traveler: User,
    provider: User,
    clock: Clock,
    days_late: int,
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    booking, starts = await _booking(db_session, traveler, provider)
    clock(starts + timedelta(hours=days_late))
    r = await client.patch(
        f"/api/v1/admin/bookings/{booking.id}",
        headers=auth_headers(admin),
        json={"status": "cancelled", "reason": "Sandstorm"},
    )
    assert (r.status_code, *_recorded(r.json())) == (200, "admin", 0, "0.00")


async def test_a_suspended_traveler_is_cancelled_by_the_system(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    booking, _ = await _booking(db_session, traveler, provider, S.pending)
    r = await client.patch(
        f"/api/v1/admin/users/{traveler.id}/status",
        headers=auth_headers(admin),
        json={"status": "suspended", "reason": "Fraud"},
    )
    assert r.status_code == 200, r.text
    r = await client.get(f"/api/v1/admin/bookings/{booking.id}", headers=auth_headers(admin))
    assert _recorded(r.json()) == ("system", 0, "0.00")


async def test_a_no_show_costs_everything_until_it_is_corrected(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, clock: Clock
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    booking, starts = await _booking(db_session, traveler, provider, free_cancellation=True)
    clock(starts)
    r = await client.post(
        f"/api/v1/provider/bookings/{booking.id}/no-show", headers=auth_headers(provider)
    )
    assert (r.status_code, *_recorded(r.json())) == (200, None, 100, "33.33")
    for status, recorded in (
        ("completed", (None, None, None)),
        ("no_show", (None, 100, "33.33")),
    ):
        r = await client.patch(
            f"/api/v1/admin/bookings/{booking.id}",
            headers=auth_headers(admin),
            json={"status": status},
        )
        assert (r.status_code, _recorded(r.json())) == (200, recorded)


async def test_two_cancellations_at_once_record_one(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as s:
        traveler, provider = await make_user(s), await make_provider(s)
        admin = await make_user(s, role=UserRole.admin)
        tour = await make_tour(s, provider, status=TourStatus.published)
        date = await make_tour_date(s, tour, days_from_now=1)  # within 24 hours: 100%
        booking = await make_booking(s, traveler, tour, date, status=S.accepted)
        await s.commit()

    async def as_traveler() -> None:
        async with sessions() as s:
            await BookingService(s).cancel_own(traveler, booking.id, None, None, Decimal("100"))

    async def as_admin() -> None:
        body = schemas.AdminBookingCancel(status="cancelled", reason="Storm")
        async with sessions() as s:
            await BookingService(s).update_as_admin(admin, booking.id, body, None)

    results = await asyncio.gather(as_traveler(), as_admin(), return_exceptions=True)
    (refused,) = [r for r in results if r is not None]
    assert isinstance(refused, ConflictError) and refused.code == "INVALID_STATE_TRANSITION"
    async with sessions() as s:
        saved = await s.get_one(Booking, booking.id)
        assert (saved.cancelled_by, saved.penalty_percent) in (("traveler", 100), ("admin", 0))
        assert (await s.get_one(TourDate, date.id)).reserved_capacity == 0
