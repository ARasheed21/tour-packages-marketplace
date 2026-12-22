"""Every tour has a policy, and every booking keeps its own copy of it."""

from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.bookings.models import Booking, BookingStatus
from app.modules.cancellation.models import CancellationPolicy, CancellationPolicyRule
from app.modules.cancellation.service import default_policy
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import User, UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

TOURS = "/api/v1/provider/tours"
FLEXIBLE = [
    {"min_hours_before": 24, "penalty_percent": 0},
    {"min_hours_before": 0, "penalty_percent": 100},
]


async def make_policy(session: AsyncSession, name: str, *rules: tuple[int, int]) -> Any:
    policy = CancellationPolicy(
        name=name,
        description=f"{name} terms.",
        rules=[CancellationPolicyRule(min_hours_before=h, penalty_percent=p) for h, p in rules],
    )
    session.add(policy)
    await session.flush()
    await session.refresh(policy, ["rules"])
    return policy


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


async def test_a_new_tour_starts_with_the_default_policy(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    r = await client.post(TOURS, headers=auth_headers(provider), json={"title": "Desert night"})
    assert r.status_code == 201, r.text
    policy = await default_policy(db_session)
    assert r.json()["cancellation_terms"] == {
        "policy_id": str(policy.id),
        "name": "Flexible",
        "description": policy.description,
        "rules": FLEXIBLE,
    }


async def test_a_tour_from_the_version_before_can_still_be_sent_for_review(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    tour = await make_tour(db_session, provider, cancellation_policy_id=None)
    r = await client.get(f"{TOURS}/{tour.id}", headers=auth_headers(provider))
    assert r.json()["cancellation_terms"]["rules"] == FLEXIBLE
    r = await client.post(f"{TOURS}/{tour.id}/submit-review", headers=auth_headers(provider))
    assert r.status_code == 200, r.text
    policy = await default_policy(db_session)
    assert r.json()["cancellation_terms"]["policy_id"] == str(policy.id)


async def test_travelers_see_the_policy_and_not_the_old_text(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    policy = await make_policy(db_session, "Weekly", (168, 0), (24, 50), (0, 100))
    tour = await make_tour(
        db_session,
        provider,
        status=TourStatus.published,
        cancellation_policy="No refunds, ever.",
        cancellation_policy_id=policy.id,
    )
    date = await make_tour_date(db_session, tour, days_from_now=30)
    r = await client.get(f"/api/v1/tours/{tour.id}")
    assert "No refunds" not in r.text
    assert r.json()["cancellation_policy"] is None
    assert r.json()["cancellation_terms"]["name"] == "Weekly"
    # The old field now is the last free moment, for a website from before the policies.
    (listed,) = (await client.get(f"/api/v1/tours/{tour.id}/dates")).json()
    assert datetime.fromisoformat(listed["cancellation_deadline"]) == date.starts_at - timedelta(
        days=7
    )
    # The provider still sees what they wrote, and so does an admin.
    admin = await make_user(db_session, role=UserRole.admin)
    for url, user in ((TOURS, provider), ("/api/v1/admin/tours", admin)):
        r = await client.get(f"{url}/{tour.id}", headers=auth_headers(user))
        assert r.json()["cancellation_policy"] == "No refunds, ever."
        assert r.json()["cancellation_terms"]["name"] == "Weekly"


def _request(tour: Tour, date_id: Any) -> dict[str, Any]:
    return {
        "tour_id": str(tour.id),
        "tour_date_id": str(date_id),
        "number_of_travelers": 2,
        "contact_name": "Mona",
        "contact_email": "mona@example.com",
    }


@pytest.mark.parametrize("known", [True, False])
async def test_a_booking_keeps_the_terms_it_was_made_with(
    client: AsyncClient, db_session: AsyncSession, provider: User, known: bool
) -> None:
    policy = await make_policy(db_session, "Weekly", (168, 0), (0, 100))
    tour = await make_tour(
        db_session,
        provider,
        status=TourStatus.published,
        cancellation_policy_id=policy.id if known else None,
    )
    date = await make_tour_date(db_session, tour, days_from_now=30)
    h = auth_headers(await make_user(db_session))
    r = await client.post("/api/v1/bookings", headers=h, json=_request(tour, date.id))
    assert r.status_code == 201, r.text
    terms = r.json()["cancellation_terms"]
    used = policy if known else await default_policy(db_session)
    assert (terms["policy_id"], terms["name"]) == (str(used.id), used.name)

    used.name, used.description = "Renamed", "Other words."
    tour.cancellation_policy_id = (await make_policy(db_session, "Harsh", (0, 100))).id
    await db_session.flush()
    r = await client.get(f"/api/v1/bookings/{r.json()['id']}", headers=h)
    assert r.json()["cancellation_terms"] == terms


async def test_old_bookings_say_that_nothing_is_known(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    traveler = await make_user(db_session)
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    date = await make_tour_date(db_session, tour, days_from_now=3)
    old: Booking = await make_booking(
        db_session, traveler, tour, date, status=BookingStatus.cancelled, cancelled_by=None
    )
    body = (await client.get(f"/api/v1/bookings/{old.id}", headers=auth_headers(traveler))).json()
    for field in (
        "cancellation_terms",
        "cancellation_now",
        "cancelled_by",
        "penalty_percent",
        "penalty_amount",
    ):
        assert body[field] is None, field
