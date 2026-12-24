"""Requests that really run at the same time, each on its own database connection."""

import asyncio
import uuid
from collections import Counter
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.modules.bookings.models import Booking, BookingStatus, CancelledBy
from app.modules.bookings.repository import BookingRepository
from app.modules.bookings.schemas import BookingCreate
from app.modules.bookings.service import BookingService
from app.modules.bookings.states import BookingAction
from app.modules.bookings.workflow import apply_action
from app.modules.providers.service import ProviderService
from app.modules.settings.models import PlatformSetting
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import User, UserRole
from tests.factories import make_provider, make_tour, make_tour_date, make_user

Sessions = async_sessionmaker[AsyncSession]
HOLDING = (BookingStatus.pending, BookingStatus.accepted, BookingStatus.completed)


async def _setup(sessions: Sessions, *, dates: int = 1) -> tuple[User, User, Tour, list[TourDate]]:
    async with sessions() as s:
        provider = await make_provider(s)
        traveler = await make_user(s)
        tour = await make_tour(s, provider, status=TourStatus.published)
        items = [
            await make_tour_date(s, tour, days_from_now=5 + i, capacity=10) for i in range(dates)
        ]
        await s.commit()
    return provider, traveler, tour, items


async def _people(sessions: Sessions, count: int) -> list[User]:
    """Several travelers, because each can have one waiting request per date."""
    async with sessions() as s:
        people = [await make_user(s) for _ in range(count)]
        await s.commit()
    return people


def _request(tour: Tour, date: TourDate, travelers: int = 2) -> BookingCreate:
    return BookingCreate(
        tour_id=tour.id,
        tour_date_id=date.id,
        number_of_travelers=travelers,
        contact_name="Mona",
        contact_email="mona@example.com",
    )


async def _book(
    sessions: Sessions, user: User, body: BookingCreate, key: str | None = None
) -> uuid.UUID | str:
    """The new booking's id, or the error code."""
    async with sessions() as s:
        try:
            return (await BookingService(s).create(user, body, None, key)).id
        except AppError as exc:
            return exc.code


async def assert_places_add_up(sessions: Sessions, date: TourDate) -> int:
    async with sessions() as s:
        fresh = await s.get(TourDate, date.id)
        assert fresh is not None
        held = select(func.coalesce(func.sum(Booking.number_of_travelers), 0)).where(
            Booking.tour_date_id == date.id, Booking.status.in_(HOLDING)
        )
        assert fresh.reserved_capacity == (await s.execute(held)).scalar_one()
        return fresh.reserved_capacity


async def test_a_date_is_never_oversold(sessions: Sessions) -> None:
    _, _, tour, [date] = await _setup(sessions)
    async with sessions() as s:
        travelers = [await make_user(s) for _ in range(20)]
        await s.commit()
    results = await asyncio.gather(*(_book(sessions, t, _request(tour, date)) for t in travelers))
    codes = Counter(r if isinstance(r, str) else "booked" for r in results)
    assert codes == {"booked": 5, "INSUFFICIENT_CAPACITY": 15}
    assert await assert_places_add_up(sessions, date) == 10


async def test_simultaneous_double_click_books_once(sessions: Sessions) -> None:
    _, traveler, tour, [date] = await _setup(sessions)
    # 6 of 10 places: a second reservation would not even fit, yet every click must succeed.
    body = _request(tour, date, travelers=6)
    results = await asyncio.gather(*(_book(sessions, traveler, body, "k1") for _ in range(5)))
    assert len(set(results)) == 1 and isinstance(results[0], uuid.UUID), results
    assert await assert_places_add_up(sessions, date) == 6


async def test_one_key_for_two_dates_at_once(sessions: Sessions) -> None:
    _, traveler, tour, dates = await _setup(sessions, dates=2)
    for attempt in range(5):
        results = await asyncio.gather(
            *(_book(sessions, traveler, _request(tour, d, 1), f"k{attempt}") for d in dates)
        )
        kinds = Counter(r if isinstance(r, str) else "booked" for r in results)
        assert kinds == {"booked": 1, "IDEMPOTENCY_CONFLICT": 1}
        async with sessions() as s:  # a traveler waits for one answer per date
            await s.execute(update(Booking).values(status=BookingStatus.accepted))
            await s.commit()
    totals = [await assert_places_add_up(sessions, d) for d in dates]
    assert sum(totals) == 5


async def test_two_people_acting_on_one_booking(sessions: Sessions) -> None:
    """Whoever comes second sees the new status, so places are never released twice."""
    provider, traveler, tour, [date] = await _setup(sessions)

    async def act(user: User, method: str, booking_id: uuid.UUID) -> str:
        async with sessions() as s:
            service = BookingService(s)
            try:
                if method == "cancel":
                    await service.cancel_own(user, booking_id, None, None)
                elif method == "accept":
                    await service.accept(user, booking_id, None, None)
                else:
                    await service.reject(user, booking_id, "No", None)
                return "ok"
            except AppError as exc:
                return exc.code

    for attempt in range(12):
        booking_id = await _book(sessions, traveler, _request(tour, date, 4))
        assert isinstance(booking_id, uuid.UUID)
        other = "reject" if attempt % 2 else "accept"
        results = await asyncio.gather(
            act(traveler, "cancel", booking_id), act(provider, other, booking_id)
        )
        # Cancelling works before and after an accept; everything else has one winner.
        assert "ok" in results
        assert set(results) <= {"ok", "INVALID_STATE_TRANSITION"}
        async with sessions() as s:
            booking, fresh = await s.get(Booking, booking_id), await s.get(Tour, tour.id)
            assert booking and fresh
            assert booking.status in (BookingStatus.cancelled, BookingStatus.rejected)
            assert fresh.booking_count == 0
        assert await assert_places_add_up(sessions, date) == 0


async def test_booking_while_the_provider_is_suspended(sessions: Sessions) -> None:
    async with sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        await s.commit()

    async def suspend(provider: User) -> None:
        assert provider.provider_profile is not None
        async with sessions() as s:
            await ProviderService(s).suspend(provider.provider_profile.id, admin, None)

    travelers = await _people(sessions, 3)
    for _ in range(8):
        provider, _, tour, [date] = await _setup(sessions)
        results = await asyncio.gather(
            *(_book(sessions, who, _request(tour, date)) for who in travelers), suspend(provider)
        )
        assert {r for r in results if isinstance(r, str)} <= {"NOT_FOUND"}
        async with sessions() as s:
            stmt = select(Booking.status).where(Booking.tour_id == tour.id)
            assert set((await s.execute(stmt)).scalars()) <= {BookingStatus.rejected}
        assert await assert_places_add_up(sessions, date) == 0


async def test_suspension_waits_for_a_booking_in_progress(sessions: Sessions) -> None:
    provider, traveler, tour, [date] = await _setup(sessions)
    assert provider.provider_profile is not None
    async with sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        await s.commit()
    async with sessions() as booking, sessions() as suspending:
        assert await BookingRepository(booking).lock_public_tour(tour.id) is not None
        task = asyncio.create_task(
            ProviderService(suspending).suspend(provider.provider_profile.id, admin, None)
        )
        await asyncio.sleep(0.4)
        assert not task.done()
        created = await BookingService(booking).create(traveler, _request(tour, date), None)
        await task
    async with sessions() as s:
        fresh = await s.get(Booking, created.id)
        assert fresh is not None and fresh.status is BookingStatus.rejected
    assert await assert_places_add_up(sessions, date) == 0


async def test_suspension_and_cancellation_on_an_offline_tour(sessions: Sessions) -> None:
    """Only published tours are taken offline, so the suspension has to lock this one itself."""
    provider, traveler, tour, [date] = await _setup(sessions)
    assert provider.provider_profile is not None
    [other] = await _people(sessions, 1)
    ids = [await _book(sessions, who, _request(tour, date)) for who in (traveler, other)]
    assert not any(isinstance(i, str) for i in ids)
    async with sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        await s.execute(update(Tour).values(status=TourStatus.unpublished))
        await s.commit()
    async with sessions() as cancelling, sessions() as suspending:
        booking = await cancelling.get(Booking, ids[0])
        assert booking is not None
        await apply_action(
            cancelling,
            booking,
            BookingAction.cancel,
            actor_id=traveler.id,
            request=None,
            cancelled_by=CancelledBy.traveler,
        )
        await cancelling.flush()
        task = asyncio.create_task(
            ProviderService(suspending).suspend(provider.provider_profile.id, admin, None)
        )
        await asyncio.sleep(0.4)
        assert not task.done()
        await cancelling.commit()
        await task
    assert await assert_places_add_up(sessions, date) == 0


async def test_second_click_just_after_the_first(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first click commits, and the tour goes offline, after the second click looked."""
    _, traveler, tour, [date] = await _setup(sessions)
    first = await _book(sessions, traveler, _request(tour, date), "k")
    real, calls = BookingRepository.get_by_key, 0

    async def miss_once(self: BookingRepository, *args: Any) -> Booking | None:
        nonlocal calls
        calls += 1
        return None if calls == 1 else await real(self, *args)

    for status in (TourStatus.published, TourStatus.unpublished):
        calls = 0
        async with sessions() as s:
            await s.execute(update(Tour).values(status=status))
            await s.commit()
        async with sessions() as second, sessions() as other:
            with monkeypatch.context() as patch:
                patch.setattr(BookingRepository, "get_by_key", miss_once)
                again = await BookingService(second).create(
                    traveler, _request(tour, date), None, "k"
                )
            assert again.id == first
            # It must not keep the date locked while the response is sent.
            await other.execute(
                select(TourDate).where(TourDate.id == date.id).with_for_update(nowait=True)
            )
    assert await assert_places_add_up(sessions, date) == 2


async def test_open_request_limit_counts_simultaneous_requests(sessions: Sessions) -> None:
    _, traveler, tour, dates = await _setup(sessions, dates=3)
    async with sessions() as s:
        s.add(PlatformSetting(key="max_open_requests_per_traveler", value=2))
        await s.commit()
    results = await asyncio.gather(
        *(_book(sessions, traveler, _request(tour, d, 1)) for d in dates * 3)
    )
    codes = Counter(r if isinstance(r, str) else "booked" for r in results)
    assert codes["booked"] == 2 and codes["TOO_MANY_OPEN_REQUESTS"] >= 3
    assert set(codes) <= {"booked", "TOO_MANY_OPEN_REQUESTS", "DATE_ALREADY_REQUESTED"}


async def test_one_open_request_per_date_when_sent_at_once(sessions: Sessions) -> None:
    _, traveler, tour, dates = await _setup(sessions)
    results = await asyncio.gather(
        *(_book(sessions, traveler, _request(tour, dates[0], 1)) for _ in range(5))
    )
    codes = Counter(r if isinstance(r, str) else "booked" for r in results)
    assert codes == {"booked": 1, "DATE_ALREADY_REQUESTED": 4}
    assert await assert_places_add_up(sessions, dates[0]) == 1
