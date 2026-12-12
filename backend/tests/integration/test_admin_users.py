import asyncio
import contextlib
from collections import Counter
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.core.clock import utc_now
from app.core.errors import AppError
from app.core.security import new_opaque_token
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import RefreshToken
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.schemas import BookingCreate
from app.modules.bookings.service import BookingService
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.admin import UserAdminService
from app.modules.users.models import ApprovalStatus, ProviderProfile, User, UserRole, UserStatus
from tests.factories import (
    DEFAULT_PASSWORD,
    make_booking,
    make_provider,
    make_tour,
    make_tour_date,
    make_user,
)
from tests.helpers import auth_headers

URL = "/api/v1/admin/users"
Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, role=UserRole.admin, name="Root", email="root@example.com")


async def _set(client: AsyncClient, admin: User, user: User, status: str, **extra: Any) -> Any:
    return await client.patch(
        f"{URL}/{user.id}/status", headers=auth_headers(admin), json={"status": status, **extra}
    )


async def test_list_filters_and_total(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    h = auth_headers(admin)
    mona = await make_user(db_session, name="Mona Adel", email="m.adel@example.com")
    percent = await make_user(db_session, name="100% Sam", email="sam_x@example.com")
    await make_user(db_session, name="1000 Sam", email="samax@example.com")
    blocked = await make_user(db_session, name="Blocked", status=UserStatus.suspended)
    provider = await make_provider(db_session, business_name="Nile Tours")

    async def listed(**params: Any) -> tuple[list[str], int]:
        r = await client.get(URL, headers=h, params=params)
        assert r.status_code == 200, r.text
        assert "password" not in r.text
        return [u["id"] for u in r.json()["items"]], r.json()["page"]["total"]

    ids, total = await listed()
    assert (ids[0], total, len(ids)) == (str(provider.id), 6, 6)
    assert await listed(role="provider") == ([str(provider.id)], 1)
    assert await listed(status="suspended") == ([str(blocked.id)], 1)
    assert await listed(q="ADEL") == ([str(mona.id)], 1)
    assert await listed(q="m.adel@") == ([str(mona.id)], 1)
    assert await listed(q="100%") == ([str(percent.id)], 1)
    assert await listed(q="sam_x") == ([str(percent.id)], 1)
    assert (await client.get(URL, headers=h, params={"q": "a\x00"})).status_code == 422

    page = (await client.get(URL, headers=h, params={"limit": 4})).json()
    rest = await client.get(
        URL, headers=h, params={"limit": 4, "cursor": page["page"]["next_cursor"]}
    )
    assert [u["id"] for u in page["items"] + rest.json()["items"]] == ids
    assert page["page"]["total"] == rest.json()["page"]["total"] == 6  # not what is left

    one = (await client.get(f"{URL}/{provider.id}", headers=h)).json()
    assert one["provider"]["business_name"] == "Nile Tours"
    assert (await client.get(f"{URL}/{uuid7()}", headers=h)).status_code == 404


async def test_suspend_and_reactivate(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    user = await make_user(db_session, email="mona@example.com")
    login = {"email": "mona@example.com", "password": DEFAULT_PASSWORD}
    r = await client.post("/api/v1/auth/login", json=login)
    client.cookies.set("refresh_token", r.cookies["refresh_token"])

    r = await _set(client, admin, user, "suspended", reason="Fake bookings")
    assert (r.status_code, r.json()["status"]) == (200, "suspended")
    r = await client.get("/api/v1/me", headers=auth_headers(user))
    assert (r.status_code, r.json()["error"]["code"]) == (403, "ACCOUNT_SUSPENDED")
    assert (await client.post("/api/v1/auth/login", json=login)).status_code == 403
    r = await client.post("/api/v1/auth/refresh")
    assert r.json()["error"]["code"] == "REFRESH_TOKEN_REUSED"
    r = await _set(client, admin, user, "suspended")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "INVALID_STATE_TRANSITION")

    assert (await _set(client, admin, user, "active")).json()["status"] == "active"
    assert (await client.post("/api/v1/auth/login", json=login)).status_code == 200
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.entity_id == user.id, AuditEvent.action != "user.logged_in")
        .order_by(AuditEvent.id)
    )
    events = [(e.action, e.actor_id, e.metadata_) for e in (await db_session.scalars(stmt)).all()]
    assert events == [
        (
            "user.suspended",
            admin.id,
            {"from": "active", "to": "suspended", "reason": "Fake bookings"},
        ),
        ("user.reactivated", admin.id, {"from": "suspended", "to": "active"}),
    ]


async def test_refused_changes(client: AsyncClient, db_session: AsyncSession, admin: User) -> None:
    r = await _set(client, admin, admin, "suspended")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "CANNOT_CHANGE_OWN_STATUS")
    user = await make_user(db_session)
    for body in ({}, {"status": "deleted"}, {"status": "suspended", "role": "admin"}):
        r = await client.patch(f"{URL}/{user.id}/status", headers=auth_headers(admin), json=body)
        assert r.status_code == 422, body
    r = await client.patch(
        f"{URL}/{uuid7()}/status", headers=auth_headers(admin), json={"status": "suspended"}
    )
    assert r.status_code == 404


async def test_suspending_a_providers_account(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    provider, traveler = await make_provider(db_session), await make_user(db_session)
    profile = provider.provider_profile
    assert profile is not None
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    date = await make_tour_date(db_session, tour)
    booking = await make_booking(db_session, traveler, tour, date)

    r = await _set(client, admin, provider, "suspended")
    assert r.json()["provider"]["approval_status"] == "suspended"
    for item in (tour, date, booking):
        await db_session.refresh(item)
    assert tour.status is TourStatus.unpublished
    assert (booking.status, date.reserved_capacity) == (BookingStatus.rejected, 0)

    # Nobody can be approved while the account behind the profile is suspended.
    approve = f"/api/v1/admin/providers/{profile.id}/approve"
    r = await client.post(approve, headers=auth_headers(admin))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "ACCOUNT_SUSPENDED")
    r = await _set(client, admin, provider, "active")
    assert r.json()["provider"]["approval_status"] == "suspended"  # an admin decides that
    assert (await client.post(approve, headers=auth_headers(admin))).status_code == 200


async def test_suspending_a_provider_that_was_never_approved(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    provider = await make_provider(db_session, approval_status=ApprovalStatus.pending)
    r = await _set(client, admin, provider, "suspended")
    assert r.json()["status"] == "suspended"
    assert r.json()["provider"]["approval_status"] == "pending"


async def test_suspending_a_traveler_frees_their_places(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    traveler, other = await make_user(db_session), await make_user(db_session)
    tour = await make_tour(db_session, await make_provider(db_session), status=TourStatus.published)
    date = await make_tour_date(db_session, tour)
    waiting = await make_booking(db_session, traveler, tour, date, travelers=3)
    accepted = await make_booking(
        db_session, traveler, tour, date, travelers=2, status=BookingStatus.accepted
    )
    foreign = await make_booking(db_session, other, tour, date, travelers=1)
    assert (await _set(client, admin, traveler, "suspended")).status_code == 200
    for item in (waiting, accepted, foreign, date):
        await db_session.refresh(item)
    assert waiting.status is BookingStatus.cancelled
    assert (accepted.status, foreign.status) == (BookingStatus.accepted, BookingStatus.pending)
    assert date.reserved_capacity == 3
    stmt = select(AuditEvent).where(AuditEvent.entity_id == waiting.id)
    event = (await db_session.execute(stmt)).scalar_one()
    assert (event.actor_id, (event.metadata_ or {})["reason"]) == (admin.id, "traveler_suspended")


async def test_two_admins_cannot_suspend_each_other(sessions: Sessions) -> None:
    async def suspend(actor: User, target: User) -> str:
        async with sessions() as s:
            try:
                await UserAdminService(s).set_status(
                    target.id, UserStatus.suspended, None, actor, None
                )
                return "ok"
            except AppError as exc:
                return exc.code

    for _ in range(6):
        async with sessions() as s:
            first, second = [await make_user(s, role=UserRole.admin) for _ in range(2)]
            await s.commit()
        results = await asyncio.gather(suspend(first, second), suspend(second, first))
        assert Counter(results) == {"ok": 1, "ACCOUNT_SUSPENDED": 1}


async def test_account_suspension_against_everything_else(sessions: Sessions) -> None:
    """Suspending a provider's account and one of their travelers while bookings come in."""

    async def book(user: User, tour: Tour, date_id: Any) -> None:
        async with sessions() as s:
            body = BookingCreate(
                tour_id=tour.id, tour_date_id=date_id, number_of_travelers=1,
                contact_name="M", contact_email="m@example.com",
            )  # fmt: skip
            with contextlib.suppress(AppError):  # the tour may be offline already
                await BookingService(s).create(user, body, None)

    async def suspend(user: User, admin: User) -> None:
        async with sessions() as s:
            await UserAdminService(s).set_status(user.id, UserStatus.suspended, None, admin, None)

    for _ in range(6):
        async with sessions() as s:
            admin = await make_user(s, role=UserRole.admin)
            provider, traveler, other = (
                await make_provider(s), await make_user(s), await make_user(s)
            )  # fmt: skip
            tours = [await make_tour(s, provider, status=TourStatus.published) for _ in range(3)]
            dates = [await make_tour_date(s, t) for t in tours]
            for t, d in zip(tours, dates, strict=True):
                await make_booking(s, traveler, t, d)
            await s.commit()
        await asyncio.wait_for(
            asyncio.gather(
                suspend(provider, admin),
                suspend(traveler, admin),
                *(book(other, t, d.id) for t, d in zip(tours, dates, strict=True)),
            ),
            20,
        )
        async with sessions() as s:
            stmt = select(Booking.status).where(Booking.tour_id.in_([t.id for t in tours]))
            assert BookingStatus.pending not in set((await s.execute(stmt)).scalars())
            for d in dates:
                await s.refresh(fresh := await s.merge(d))
                assert fresh.reserved_capacity == 0


async def _suspend(sessions: Sessions, user: User, admin: User) -> None:
    async with sessions() as s:
        await UserAdminService(s).set_status(user.id, UserStatus.suspended, None, admin, None)


async def test_a_travelers_own_request_in_flight(sessions: Sessions) -> None:
    """It passed the account check before the suspension and is saved during it."""
    async with sessions() as s:
        admin, traveler = await make_user(s, role=UserRole.admin), await make_user(s)
        tour = await make_tour(s, await make_provider(s), status=TourStatus.published)
        date = await make_tour_date(s, tour)
        await s.commit()
    body = BookingCreate(
        tour_id=tour.id, tour_date_id=date.id, number_of_travelers=2,
        contact_name="M", contact_email="m@example.com",
    )  # fmt: skip

    async def book() -> None:
        async with sessions() as s:
            await BookingService(s).create(traveler, body, None)

    async with sessions() as holding:  # keeps the booking waiting after it has begun
        await holding.get(Tour, tour.id, with_for_update=True)
        booking = asyncio.create_task(book())
        await asyncio.sleep(0.3)
        suspension = asyncio.create_task(_suspend(sessions, traveler, admin))
        await asyncio.sleep(0.3)
        assert not booking.done()
        await holding.commit()
    await asyncio.wait_for(asyncio.gather(booking, suspension), 10)
    async with sessions() as s:
        assert list((await s.execute(select(Booking.status))).scalars()) == [
            BookingStatus.cancelled
        ]
    with pytest.raises(AppError) as exc:  # and one that arrives a moment later is refused
        await book()
    assert exc.value.code == "ACCOUNT_SUSPENDED"


async def test_a_provider_approved_during_the_suspension(sessions: Sessions) -> None:
    async with sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        provider = await make_provider(s, approval_status=ApprovalStatus.pending)
        await s.commit()
    assert provider.provider_profile is not None
    profile_id = provider.provider_profile.id
    async with sessions() as approving:
        profile = await approving.get(ProviderProfile, profile_id, with_for_update=True)
        assert profile is not None
        profile.approval_status = ApprovalStatus.approved
        await approving.flush()
        task = asyncio.create_task(_suspend(sessions, provider, admin))
        await asyncio.sleep(0.3)
        assert not task.done()
        await approving.commit()
        await task
    async with sessions() as s:
        profile = await s.get(ProviderProfile, profile_id)
        assert profile is not None and profile.approval_status is ApprovalStatus.suspended


async def test_no_session_comes_back_with_the_account(
    client: AsyncClient, db_session: AsyncSession, admin: User
) -> None:
    """A refresh during the suspension can leave a token that was never revoked."""
    user = await make_user(db_session, status=UserStatus.suspended)
    raw, digest = new_opaque_token()
    expires = utc_now() + timedelta(days=1)
    db_session.add(
        RefreshToken(user_id=user.id, token_hash=digest, family_id=uuid7(), expires_at=expires)
    )
    await db_session.flush()
    assert (await _set(client, admin, user, "active")).status_code == 200
    r = await client.post("/api/v1/auth/refresh", headers={"Cookie": f"refresh_token={raw}"})
    assert r.status_code == 401
