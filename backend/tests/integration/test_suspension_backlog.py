"""A provider with more open requests than one suspension has time for."""

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ConflictError
from app.modules.audit.models import AuditEvent
from app.modules.bookings import closing
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.workflow import close_request_of_suspended
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import ApprovalStatus, User, UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

S = BookingStatus


async def _requests(session: AsyncSession, provider: User, count: int) -> list[Booking]:
    tour = await make_tour(session, provider, status=TourStatus.published)
    date = await make_tour_date(session, tour, capacity=1000)
    return [
        await make_booking(session, await make_user(session), tour, date, travelers=1)
        for _ in range(count)
    ]


async def _suspend(client: AsyncClient, admin: User, provider: User) -> Any:
    assert provider.provider_profile is not None
    return await client.post(
        f"/api/v1/admin/providers/{provider.provider_profile.id}/suspend",
        headers=auth_headers(admin),
    )


async def _left(session: AsyncSession) -> int:
    found = await session.scalar(select(func.count()).where(Booking.status == S.pending))
    return found or 0


async def test_the_suspension_stands_and_the_rest_is_closed_later(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider, other = await make_provider(db_session), await make_provider(db_session)
    admin = await make_user(db_session, role=UserRole.admin)
    await _requests(db_session, provider, 4)
    [kept] = await _requests(db_session, other, 1)
    monkeypatch.setattr("app.modules.providers.service.SUSPENDING_SECONDS", 0)
    r = await _suspend(client, admin, provider)
    assert (r.status_code, r.json()["approval_status"]) == (200, "suspended")
    assert await _left(db_session) == 5  # no time for any of them
    tours = await db_session.scalars(
        select(Tour.status).where(Tour.provider_id == provider.provider_profile.id)  # type: ignore[union-attr]
    )
    assert set(tours) == {TourStatus.unpublished}

    in_test = async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    assert len(await closing.finish_suspensions(in_test)) == 4
    assert await closing.finish_suspensions(in_test) == []
    await db_session.refresh(kept)
    assert kept.status is S.pending
    entries = await db_session.scalars(
        select(AuditEvent).where(AuditEvent.action == "booking.rejected")
    )
    assert [e.reason for e in entries] == ["provider_suspended"] * 4


async def test_a_booking_that_was_answered_or_paid_meanwhile_stays(
    db_session: AsyncSession,
) -> None:
    provider = await make_provider(db_session)
    [booking] = await _requests(db_session, provider, 1)
    booking.status = S.accepted
    await db_session.commit()
    assert not await close_request_of_suspended(db_session, booking.id, actor_id=None, request=None)
    await db_session.refresh(booking)
    assert booking.status is S.accepted


async def test_a_request_that_cannot_be_closed_does_not_keep_the_rest_waiting(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = await make_provider(db_session)
    admin = await make_user(db_session, role=UserRole.admin)
    first, *_ = await _requests(db_session, provider, 3)
    first_id = first.id
    real: Callable[..., Any] = closing.close_request_of_suspended

    async def failing(session: AsyncSession, booking_id: Any, **values: Any) -> bool:
        if booking_id == first_id:
            raise ConflictError("NO", "Not this one.")
        return bool(await real(session, booking_id, **values))

    monkeypatch.setattr(closing, "close_request_of_suspended", failing)
    assert (await _suspend(client, admin, provider)).status_code == 200
    assert await _left(db_session) == 1
    assert provider.provider_profile is not None
    await db_session.refresh(provider.provider_profile)
    assert provider.provider_profile.approval_status is ApprovalStatus.suspended
