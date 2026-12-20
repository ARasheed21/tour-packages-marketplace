"""The marketplace publishes an event for each change that people are told about (D§7.2).

The event is queued in the change's own transaction: no change, no event."""

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.outbox import OutboxEvent
from app.modules.bookings import workflow
from app.modules.bookings.closing import close_unanswered
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.states import cancellation_deadline
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import ApprovalStatus, User, UserRole
from tests.factories import (
    make_booking,
    make_provider,
    make_tour,
    make_tour_date,
    make_user,
)
from tests.helpers import auth_headers

S = BookingStatus
BOOKINGS = "/api/v1/bookings"
PROVIDER = "/api/v1/provider/bookings"
ADMIN_BOOKINGS = "/api/v1/admin/bookings"


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(db_session, name="Mona Traveler", email="mona-account@example.com")


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session, email="provider-account@example.com")


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin)


@pytest.fixture
async def tour(db_session: AsyncSession, provider: User) -> Tour:
    return await make_tour(db_session, provider, status=TourStatus.published, title="Luxor Day")


async def _events(session: AsyncSession, *types: str) -> list[dict[str, Any]]:
    stmt = select(OutboxEvent).order_by(OutboxEvent.id)
    if types:
        stmt = stmt.where(OutboxEvent.type.in_(types))
    return [e.payload for e in (await session.execute(stmt)).scalars()]


async def _one(session: AsyncSession, type_: str) -> dict[str, Any]:
    found = await _events(session, type_)
    assert len(found) == 1, found
    return found[0]


async def _booking(
    session: AsyncSession, traveler: User, tour: Tour, status: S = S.pending, days: int = 7
) -> Booking:
    date = await make_tour_date(session, tour, days_from_now=days, capacity=10, reserved=1)
    return await make_booking(
        session,
        traveler,
        tour,
        date,
        status=status,
        travelers=3,
        contact_email="typed@elsewhere.org",
    )


def _recipient(user: User) -> dict[str, Any]:
    return {"user_id": str(user.id), "email": user.email, "name": user.name, "locale": "en"}


# --- bookings ---------------------------------------------------------------------------


async def test_create_publishes_once_and_not_on_replay(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, tour: Tour
) -> None:
    date = await make_tour_date(db_session, tour, capacity=10)
    body = {
        "tour_id": str(tour.id),
        "tour_date_id": str(date.id),
        "number_of_travelers": 3,
        "contact_name": "Mona",
        "contact_email": "typed@elsewhere.org",
    }
    h = {**auth_headers(traveler), "Idempotency-Key": "click-1"}
    first = await client.post(BOOKINGS, headers=h, json=body)
    assert first.status_code == 201, first.text
    again = await client.post(BOOKINGS, headers=h, json=body)
    assert again.status_code in (200, 201)
    assert again.json()["id"] == first.json()["id"]

    event = await _one(db_session, "BookingCreated")
    assert event["actor_id"] == str(traveler.id)
    data = event["data"]
    assert data["provider"] == _recipient(provider)  # the account, not the contact address
    assert data["booking"]["booking_id"] == first.json()["id"]
    assert data["booking"]["tour_title"] == "Luxor Day"
    assert data["booking"]["travelers"] == 3
    assert data["booking"]["total_price"] == "150.00"
    assert data["booking"]["tour_date"] == str(date.date)


async def test_accept_publishes_with_account_emails(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    r = await client.post(
        f"{PROVIDER}/{booking.id}/accept", headers=auth_headers(provider), json={"note": "See you"}
    )
    assert r.status_code == 200
    event = await _one(db_session, "BookingAccepted")
    assert event["actor_id"] == str(provider.id)
    data = event["data"]
    assert (data["note"], data["booking"]["booking_id"]) == ("See you", str(booking.id))
    assert data["traveler"] == _recipient(traveler)  # not typed@elsewhere.org
    assert data["provider"] == _recipient(provider)
    assert "typed@elsewhere.org" not in str(event)


async def test_an_address_email_validation_rejects_does_not_block_the_change(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    traveler.email = "omar@nile.test"  # EmailStr rejects the reserved .test domain
    await db_session.flush()
    r = await client.post(
        f"{PROVIDER}/{booking.id}/accept", headers=auth_headers(provider), json={"note": "ok"}
    )
    assert r.status_code == 200, r.text
    event = await _one(db_session, "BookingAccepted")
    assert event["data"]["traveler"]["email"] == "omar@nile.test"


async def test_reject_publishes_cause_provider(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    r = await client.post(
        f"{PROVIDER}/{booking.id}/reject", headers=auth_headers(provider), json={"note": "Full"}
    )
    assert r.status_code == 200
    event = await _one(db_session, "BookingRejected")
    assert event["actor_id"] == str(provider.id)
    assert (event["data"]["cause"], event["data"]["note"]) == ("provider", "Full")
    assert event["data"]["traveler"]["email"] == traveler.email


async def test_traveler_cancel(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    r = await client.post(
        f"{BOOKINGS}/{booking.id}/cancel", headers=auth_headers(traveler), json={"reason": "Ill"}
    )
    assert r.status_code == 200
    event = await _one(db_session, "BookingCancelled")
    assert event["actor_id"] == str(traveler.id)
    assert (event["data"]["cancelled_by"], event["data"]["reason"]) == ("traveler", "Ill")
    assert event["data"]["provider"]["email"] == provider.email


async def test_admin_cancel_and_complete(
    client: AsyncClient,
    db_session: AsyncSession,
    traveler: User,
    admin: User,
    tour: Tour,
) -> None:
    cancelled = await _booking(db_session, traveler, tour, S.accepted)
    r = await client.patch(
        f"{ADMIN_BOOKINGS}/{cancelled.id}",
        headers=auth_headers(admin),
        json={"status": "cancelled", "reason": "Sandstorm"},
    )
    assert r.status_code == 200, r.text
    event = await _one(db_session, "BookingCancelled")
    assert event["actor_id"] == str(admin.id)
    assert (event["data"]["cancelled_by"], event["data"]["reason"]) == ("admin", "Sandstorm")

    done = await _booking(db_session, traveler, tour, S.accepted, days=0)
    r = await client.patch(
        f"{ADMIN_BOOKINGS}/{done.id}", headers=auth_headers(admin), json={"status": "completed"}
    )
    assert r.status_code == 200, r.text
    event = await _one(db_session, "BookingCompleted")
    assert event["actor_id"] == str(admin.id)
    assert event["data"]["booking"]["booking_id"] == str(done.id)


async def test_provider_completes(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour, S.accepted, days=0)
    r = await client.post(f"{PROVIDER}/{booking.id}/complete", headers=auth_headers(provider))
    assert r.status_code == 200
    event = await _one(db_session, "BookingCompleted")
    assert event["actor_id"] == str(provider.id)
    assert event["data"]["traveler"]["email"] == traveler.email


async def test_expiry_sweep_publishes_booking_expired(
    db_session: AsyncSession, traveler: User, provider: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    booking.created_at = utc_now() - timedelta(hours=500)
    await db_session.flush()
    sessions = async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    assert await close_unanswered(sessions) == [booking.id]
    assert await _events(db_session, "BookingRejected") == []
    event = await _one(db_session, "BookingExpired")
    assert event["actor_id"] is None
    assert event["data"]["reason"] == "no_answer"
    assert event["data"]["booking"]["booking_id"] == str(booking.id)
    assert event["data"]["traveler"]["email"] == traveler.email
    assert event["data"]["provider"]["email"] == provider.email


async def test_provider_suspension_publishes_provider_unavailable(
    client: AsyncClient, db_session: AsyncSession, traveler: User, admin: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    other = await _booking(db_session, traveler, tour, days=9)
    profile = tour.provider_id
    r = await client.post(f"/api/v1/admin/providers/{profile}/suspend", headers=auth_headers(admin))
    assert r.status_code == 200, r.text
    events = await _events(db_session, "BookingRejected")
    assert {e["data"]["booking"]["booking_id"] for e in events} == {str(booking.id), str(other.id)}
    for e in events:
        assert e["actor_id"] == str(admin.id)
        assert e["data"]["cause"] == "provider_unavailable"


async def test_traveler_suspension_is_cancelled_by_system(
    client: AsyncClient, db_session: AsyncSession, traveler: User, admin: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour)
    r = await client.patch(
        f"/api/v1/admin/users/{traveler.id}/status",
        headers=auth_headers(admin),
        json={"status": "suspended"},
    )
    assert r.status_code == 200, r.text
    event = await _one(db_session, "BookingCancelled")
    assert event["actor_id"] == str(admin.id)
    assert event["data"]["cancelled_by"] == "system"
    assert event["data"]["booking"]["booking_id"] == str(booking.id)


async def test_a_refused_action_publishes_nothing(
    client: AsyncClient,
    db_session: AsyncSession,
    traveler: User,
    tour: Tour,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    booking = await _booking(db_session, traveler, tour, S.accepted)
    await db_session.refresh(booking, ["tour_date"])
    deadline = cancellation_deadline(booking.starts_at, 24)
    monkeypatch.setattr(workflow, "utc_now", lambda: deadline + timedelta(seconds=1))
    r = await client.post(f"{BOOKINGS}/{booking.id}/cancel", headers=auth_headers(traveler))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "CANCELLATION_WINDOW_CLOSED"
    assert await _events(db_session) == []


async def test_a_change_that_rolls_back_after_publish_leaves_no_event(
    client: AsyncClient,
    db_session: AsyncSession,
    traveler: User,
    provider: User,
    tour: Tour,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    booking = await _booking(db_session, traveler, tour)

    # The event row is inserted in the transaction; the request then fails and rolls it back.
    seen: list[int] = []
    original = workflow.publish_booking_change

    async def spy(*args: Any, **kwargs: Any) -> None:
        await original(*args, **kwargs)
        seen.append(len(await _events(args[0])))
        raise RuntimeError("boom after publish")

    monkeypatch.setattr(workflow, "publish_booking_change", spy)
    r = await client.post(f"{PROVIDER}/{booking.id}/accept", headers=auth_headers(provider))
    assert r.status_code == 500
    assert seen == [1]  # it was inserted in the transaction ...
    await db_session.rollback()  # ... which the failed request rolled back
    assert await _events(db_session) == []


# --- tours, providers, reviews ------------------------------------------------------------


async def test_tour_approve_and_reject(
    client: AsyncClient, db_session: AsyncSession, provider: User, admin: User
) -> None:
    ha = auth_headers(admin)
    rejected = await make_tour(
        db_session, provider, status=TourStatus.pending_review, title="Rejected One"
    )
    r = await client.post(
        f"/api/v1/admin/tours/{rejected.id}/reject", headers=ha, json={"reason": "Blurry"}
    )
    assert r.status_code == 200, r.text
    event = await _one(db_session, "TourRejected")
    assert event["actor_id"] == str(admin.id)
    assert event["data"] == {
        "tour_id": str(rejected.id),
        "tour_title": "Rejected One",
        "reason": "Blurry",
        "provider": _recipient(provider),
    }

    approved = await make_tour(
        db_session, provider, status=TourStatus.pending_review, title="Approved One"
    )
    r = await client.post(f"/api/v1/admin/tours/{approved.id}/approve", headers=ha)
    assert r.status_code == 200, r.text
    event = await _one(db_session, "TourApproved")
    assert event["data"]["tour_title"] == "Approved One"
    assert event["data"]["provider"]["email"] == provider.email


async def test_provider_approve_and_reject(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    ha = auth_headers(admin)
    p1 = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    p2 = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    assert p1.provider_profile and p2.provider_profile
    r = await client.post(f"/api/v1/admin/providers/{p1.provider_profile.id}/approve", headers=ha)
    assert r.status_code == 200
    event = await _one(db_session, "ProviderApproved")
    assert event["actor_id"] == str(admin.id)
    assert event["data"]["provider_id"] == str(p1.provider_profile.id)
    assert event["data"]["provider"] == _recipient(p1)

    r = await client.post(
        f"/api/v1/admin/providers/{p2.provider_profile.id}/reject",
        headers=ha,
        json={"reason": "No license"},
    )
    assert r.status_code == 200
    event = await _one(db_session, "ProviderRejected")
    assert event["data"]["reason"] == "No license"
    assert event["data"]["provider"]["email"] == p2.email


async def test_review_publishes_review_submitted(
    client: AsyncClient, db_session: AsyncSession, traveler: User, provider: User, tour: Tour
) -> None:
    booking = await _booking(db_session, traveler, tour, S.completed, days=-3)
    r = await client.post(
        f"{BOOKINGS}/{booking.id}/reviews",
        headers=auth_headers(traveler),
        json={"rating": 4, "comment": "Lovely"},
    )
    assert r.status_code == 201, r.text
    event = await _one(db_session, "ReviewSubmitted")
    assert event["actor_id"] == str(traveler.id)
    assert event["data"] == {
        "review_id": r.json()["id"],
        "tour_id": str(tour.id),
        "tour_title": "Luxor Day",
        "rating": 4,
        "provider": _recipient(provider),
    }
    assert "Lovely" not in str(event)
    assert await _events(db_session, "BookingCreated") == []
