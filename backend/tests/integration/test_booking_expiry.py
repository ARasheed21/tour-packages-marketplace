"""Requests nobody answers close by themselves. On real connections, as the loop runs."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.config import get_settings
from app.core.email import FailoverEmailSender, ProviderHealth
from app.core.errors import AppError
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.bookings import closing
from app.modules.bookings.closing import close_unanswered, run_expiry_loop
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.service import BookingService
from app.modules.providers.service import ProviderService
from app.modules.settings.models import PlatformSetting
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import User, UserRole
from tests.conftest import FakeEmailSender
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user

Sessions = async_sessionmaker[AsyncSession]
S = BookingStatus


class World:
    """One published tour with one date, and helpers to age bookings on it."""

    def __init__(self, sessions: Sessions, provider: User, traveler: User, date: TourDate) -> None:
        self.sessions, self.provider, self.traveler, self.date = sessions, provider, traveler, date

    async def booking(self, *, hours_old: float, status: S = S.pending) -> uuid.UUID:
        async with self.sessions() as s:
            date = await s.get(TourDate, self.date.id)
            assert date is not None
            tour = await s.get(Tour, date.tour_id)
            assert tour is not None
            booking = await make_booking(
                s, self.traveler, tour, date, status=status,
                created_at=utc_now() - timedelta(hours=hours_old),
            )  # fmt: skip
            await s.commit()
            return booking.id

    async def get(self, booking_id: uuid.UUID) -> Booking:
        async with self.sessions() as s:
            booking = await s.get(Booking, booking_id)
            assert booking is not None
            return booking

    async def reserved(self) -> int:
        async with self.sessions() as s:
            date = await s.get(TourDate, self.date.id)
            assert date is not None
            return date.reserved_capacity


@pytest.fixture
async def world(sessions: Sessions) -> AsyncIterator[World]:
    async with sessions() as s:
        provider, traveler = await make_provider(s), await make_user(s)
        tour = await make_tour(s, provider, status=TourStatus.published)
        date = await make_tour_date(s, tour, capacity=100)
        await s.commit()
    yield World(sessions, provider, traveler, date)


async def test_only_old_unanswered_requests_close(sessions: Sessions, world: World) -> None:
    old = await world.booking(hours_old=48.02)
    fresh = await world.booking(hours_old=47)
    accepted = await world.booking(hours_old=500, status=S.accepted)
    assert await world.reserved() == 6

    assert await close_unanswered(sessions) == [old]
    closed = await world.get(old)
    assert (closed.status, closed.expired_reason) == (S.expired, "no_answer")
    assert closed.provider_note and "48 hours" in closed.provider_note
    assert (await world.get(fresh)).status is S.pending
    assert (await world.get(accepted)).status is S.accepted
    assert await world.reserved() == 4
    async with sessions() as s:
        stmt = select(AuditEvent).where(AuditEvent.entity_id == old)
        event = (await s.execute(stmt)).scalar_one()
    assert (event.action, event.actor_id) == ("booking.expired", None)
    assert event.changes == {"status": ["pending", "expired"]}
    assert (event.reason, event.actor_type) == ("no_answer", "system")
    assert await close_unanswered(sessions) == []


async def test_the_setting_changes_the_limit(sessions: Sessions, world: World) -> None:
    booking = await world.booking(hours_old=3)
    async with sessions() as s:
        s.add(PlatformSetting(key="pending_booking_expiry_hours", value=2))
        await s.commit()
    assert await close_unanswered(sessions) == [booking]
    assert "2 hours" in ((await world.get(booking)).provider_note or "")


async def test_two_sweeps_at_once_close_each_request_once(sessions: Sessions, world: World) -> None:
    ids = [await world.booking(hours_old=60) for _ in range(6)]
    results = await asyncio.gather(*(close_unanswered(sessions) for _ in range(3)))
    assert sorted(i for closed in results for i in closed) == sorted(ids)
    assert await world.reserved() == 0


async def test_a_sweep_against_an_answer_has_one_winner(sessions: Sessions, world: World) -> None:
    async def accept(booking_id: uuid.UUID) -> str:
        async with sessions() as s:
            try:
                await BookingService(s).accept(world.provider, booking_id, None, None)
                return "accepted"
            except AppError as exc:
                return exc.code

    held = 0
    for _ in range(8):
        booking_id = await world.booking(hours_old=49)
        answer, closed = await asyncio.gather(accept(booking_id), close_unanswered(sessions))
        assert (answer, closed) in (("accepted", []), ("INVALID_STATE_TRANSITION", [booking_id]))
        won = (await world.get(booking_id)).status
        assert won is (S.accepted if answer == "accepted" else S.expired)
        held += 2 if answer == "accepted" else 0
        assert await world.reserved() == held


async def test_one_failure_does_not_stop_the_rest(
    sessions: Sessions, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = [await world.booking(hours_old=60 - i) for i in range(3)]
    real = closing.apply_action

    async def fails_once(session: AsyncSession, booking: Booking, *args: Any, **kw: Any) -> None:
        await real(session, booking, *args, **kw)
        if booking.id == ids[0]:
            raise RuntimeError("boom")  # halfway: nothing of it may be saved with the next one

    monkeypatch.setattr(closing, "apply_action", fails_once)
    assert await close_unanswered(sessions) == ids[1:]
    assert (await world.get(ids[0])).status is S.pending
    assert await world.reserved() == 2


async def test_the_loop_survives_a_failing_sweep(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = asyncio.Queue[int]()

    async def sweep(*_: Any) -> list[uuid.UUID]:
        calls.put_nowait(1)
        raise ConnectionError("the database is asleep")

    monkeypatch.setattr(closing, "close_unanswered", sweep)
    task = asyncio.create_task(run_expiry_loop(sessions, 0.01))
    for _ in range(3):
        await asyncio.wait_for(calls.get(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_the_app_runs_the_loop_while_it_is_up(world: World) -> None:
    booking = await world.booking(hours_old=49)
    app = create_app(
        get_settings().model_copy(
            update={"booking_expiry_interval_seconds": 3600, "notifications_worker": "inline"}
        )
    )
    sender = FakeEmailSender()
    app.state.delivery_step.sender = FailoverEmailSender([("fake", sender)], ProviderHealth())
    before = asyncio.all_tasks()
    async with app.router.lifespan_context(app):
        assert len(asyncio.all_tasks() - before) >= 1
        for _ in range(100):
            if (await world.get(booking)).status is S.expired:
                break
            await asyncio.sleep(0.05)
        assert (await world.get(booking)).status is S.expired
        for _ in range(100):
            if sender.sent:
                break
            await asyncio.sleep(0.05)
    [(to, _, body)] = sender.sent
    assert to == world.traveler.email and "did not answer your booking request in time" in body
    assert not [t for t in asyncio.all_tasks() - before if not t.done()]


async def test_the_loop_can_be_turned_off(world: World) -> None:
    booking = await world.booking(hours_old=49)
    app = create_app(get_settings().model_copy(update={"booking_expiry_interval_seconds": 0}))
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0.3)
    assert (await world.get(booking)).status is S.pending


async def test_provider_suspended_after_the_first_check(sessions: Sessions, world: World) -> None:
    """The route's approval check can pass just before a suspension commits."""
    booking_id = await world.booking(hours_old=1, status=S.accepted)
    async with sessions() as s:
        await s.execute(
            update(TourDate).where(TourDate.id == world.date.id).values(date=utc_now().date())
        )
        await s.commit()
    profile = world.provider.provider_profile
    assert profile is not None
    async with sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        await s.commit()
        await ProviderService(s).suspend(profile.id, admin, None)
    for method in ("complete", "accept"):
        async with sessions() as s:
            service = BookingService(s)
            args = (None, None) if method == "accept" else (None,)
            with pytest.raises(AppError) as exc:
                await getattr(service, method)(world.provider, booking_id, *args)
            assert exc.value.code == "PROVIDER_SUSPENDED"
    assert (await world.get(booking_id)).status is S.accepted


async def test_a_suspension_waits_for_an_answer_in_progress(
    sessions: Sessions, world: World
) -> None:
    booking_id = await world.booking(hours_old=1)
    profile = world.provider.provider_profile
    assert profile is not None
    async with sessions() as answering, sessions() as suspending:
        admin = await make_user(suspending, role=UserRole.admin)
        await suspending.commit()
        await BookingService(answering)._lock_for_answer(world.provider, booking_id)
        task = asyncio.create_task(ProviderService(suspending).suspend(profile.id, admin, None))
        await asyncio.sleep(0.4)
        assert not task.done()
        await BookingService(answering).accept(world.provider, booking_id, None, None)
        await task
    assert (await world.get(booking_id)).status is S.accepted  # accepted bookings stay
