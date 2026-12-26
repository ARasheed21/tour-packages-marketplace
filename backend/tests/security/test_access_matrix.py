"""Every operation, called by every kind of caller, answers what scripts/access_matrix.py says."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.modules.bookings.models import BookingStatus
from app.modules.cancellation.service import default_policy
from app.modules.tours.models import TourStatus
from app.modules.users.models import ApprovalStatus, User, UserRole, UserStatus
from scripts.access_matrix import ACCESS, REFUSED, Access, Caller, is_owned
from scripts.export_openapi import build_openapi
from tests.factories import (
    make_booking,
    make_catalog,
    make_payout,
    make_provider,
    make_suggestion,
    make_tour,
    make_tour_date,
    make_user,
)
from tests.helpers import auth_headers

PLACEHOLDER = "01a26690-0000-7000-8000-000000000000"
PROVIDER_STATUS = {
    Caller.pending: ApprovalStatus.pending,
    Caller.rejected: ApprovalStatus.rejected,
    Caller.suspended_provider: ApprovalStatus.suspended,
    Caller.approved: ApprovalStatus.approved,
}


async def _user(session: AsyncSession, caller: Caller) -> User:
    if caller in PROVIDER_STATUS:
        return await make_provider(session, approval_status=PROVIDER_STATUS[caller])
    if caller is Caller.admin:
        return await make_user(session, role=UserRole.admin)
    status = UserStatus.suspended if caller is Caller.suspended_user else UserStatus.active
    return await make_user(session, status=status)


def test_every_operation_is_in_the_matrix() -> None:
    operations = {
        f"{method.upper()} {path}"
        for path, item in build_openapi()["paths"].items()
        for method in item
    }
    assert set(ACCESS) == operations


@pytest.mark.parametrize("operation", ACCESS)
async def test_access(client: AsyncClient, db_session: AsyncSession, operation: str) -> None:
    method, path = re.sub(r"\{[^}]+\}", PLACEHOLDER, operation).split()
    answers, expected = {}, {}
    for caller in Caller:
        signed_in = caller is not Caller.anonymous
        headers = auth_headers(await _user(db_session, caller)) if signed_in else {}
        r = await client.request(method, path, headers=headers, json={})
        refused = r.status_code in (401, 403)
        answers[caller] = f"{r.status_code} {r.json()['error']['code']}" if refused else "allowed"
        expected[caller] = REFUSED[ACCESS[operation]].get(caller, "allowed")
    assert answers == expected


# --- objects of somebody else ----------------------------------------------------


async def _objects(session: AsyncSession) -> tuple[dict[Access, User], dict[str, str], Any]:
    """A traveler and a provider with one of everything."""
    provider, traveler = await make_provider(session), await make_user(session)
    category, destination = await make_catalog(session)
    tour = await make_tour(
        session,
        provider,
        status=TourStatus.published,
        category=category,
        destination=destination,
    )
    await session.refresh(tour, ["images"])
    date = await make_tour_date(session, tour)
    booking = await make_booking(
        session,
        traveler,
        tour,
        date,
        status=BookingStatus.pending,
        payment_required=True,
        commission_percent=10,
    )
    owners = {Access.traveler: traveler, Access.provider: provider, Access.approved: provider}
    ids = {
        "tour_id": str(tour.id),
        "image_id": str(tour.images[0].id),
        "tour_date_id": str(date.id),
        "booking_id": str(booking.id),
        "suggestion_id": str((await make_suggestion(session, date, provider)).id),
        "payout_id": str((await make_payout(session, provider)).id),
    }
    bodies = {
        "/images/order": {"image_ids": [ids["image_id"]]},
        "/lowest-price": {"lowest_price": "40.00"},
        "/features": {"answers": {"hotel_pickup": True}},
        "/price": {"price_per_person": "60.00"},
        "/cancellation-policy": {"policy_id": str((await default_policy(session)).id)},
    }
    return owners, ids, bodies


OWNED = [operation for operation in ACCESS if is_owned(operation)]


def _body(operation: str, bodies: dict[str, Any]) -> dict[str, Any]:
    """A valid request, so that nothing but the owner can be wrong with it."""
    for end, body in bodies.items():
        if operation.endswith(end):
            return {"json": body}
    if operation.endswith("/images"):
        return {"json": {"media_id": str(uuid7())}}
    if operation.endswith("/dates") and operation.startswith("POST"):
        soon = datetime.now(UTC).date() + timedelta(days=30)
        return {"json": {"date": soon.isoformat(), "capacity": 5}}
    if operation.endswith("/reviews"):
        return {"json": {"rating": 5}}
    if operation.endswith("/report-problem"):
        return {"json": {"note": "Nobody came."}}
    if "/provider/" in operation and operation.endswith("/cancel"):
        return {"json": {"reason": "The boat broke down."}}
    if operation.endswith("/reject"):
        return {"json": {"note": "Fully booked"}}
    return {} if operation.startswith(("GET", "DELETE")) else {"json": {}}


def test_owned_operations_were_found() -> None:
    assert len(OWNED) >= 15


@pytest.mark.parametrize("operation", OWNED)
async def test_objects_of_others_do_not_exist(
    client: AsyncClient, db_session: AsyncSession, operation: str
) -> None:
    owners, ids, bodies = await _objects(db_session)
    others, _, _ = await _objects(db_session)
    method, path = operation.format(**ids).split()

    async def call(user: User) -> Any:
        return await client.request(
            method, path, headers=auth_headers(user), **_body(operation, bodies)
        )

    access = ACCESS[operation]
    r = await call(others[access])
    assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")
    r = await call(owners[access])  # the same request from its owner gets through
    assert r.status_code not in (401, 403, 404, 422), r.text
