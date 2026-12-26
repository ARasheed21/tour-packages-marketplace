"""One request holds a row lock while another wants to change the same thing.

Each test proves the second request waits and then sees the first one's result."""

import asyncio
from collections.abc import Coroutine
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.errors import AppError
from app.core.storage import LocalStorage
from app.modules.bookings.repository import BookingRepository
from app.modules.media.models import Media
from app.modules.tours.images import TourImageService
from app.modules.tours.models import PriceChange, Tour, TourDate, TourStatus
from app.modules.tours.pricing import price_at, price_log
from app.modules.tours.schemas import TourDateCreate, TourDateUpdate, TourUpdate
from app.modules.tours.service import TourService
from app.modules.users.models import User
from tests.factories import make_media, make_provider, make_tour, make_tour_date, make_tour_image
from tests.helpers import media_context

Sessions = async_sessionmaker[AsyncSession]


async def _setup(sessions: Sessions) -> tuple[User, Tour, TourDate]:
    async with sessions() as s:
        provider = await make_provider(s)
        tour = await make_tour(s, provider, with_image=False)
        date = await make_tour_date(s, tour, capacity=10)
        await s.commit()
    return provider, tour, date


async def _refused_after(holder: AsyncSession, waiting: Coroutine[Any, Any, Any]) -> str:
    task = asyncio.create_task(waiting)
    await asyncio.sleep(0.4)
    assert not task.done(), "the second request did not wait for the lock"
    await holder.commit()
    with pytest.raises(AppError) as exc:
        await task
    return exc.value.code


async def test_edit_cannot_land_after_submission(sessions: Sessions) -> None:
    provider, tour, _ = await _setup(sessions)
    async with sessions() as first, sessions() as second:
        locked = await TourService(first).get_own(provider, tour.id, for_update=True)
        locked.status = TourStatus.pending_review
        await first.flush()
        edit = TourService(second).update(provider, tour.id, TourUpdate(title="Swapped"))
        assert await _refused_after(first, edit) == "TOUR_NOT_EDITABLE"


async def test_answers_cannot_land_after_submission(sessions: Sessions) -> None:
    provider, tour, _ = await _setup(sessions)
    async with sessions() as first, sessions() as second:
        locked = await TourService(first).get_own(provider, tour.id, for_update=True)
        locked.status = TourStatus.pending_review
        await first.flush()
        save = TourService(second).set_features(provider, tour.id, {"hotel_pickup": True})
        assert await _refused_after(first, save) == "TOUR_NOT_EDITABLE"


async def test_image_limit_is_rechecked_under_the_lock(sessions: Sessions, tmp_path: Path) -> None:
    provider, tour, _ = await _setup(sessions)
    storage = LocalStorage(str(tmp_path), "http://test")
    async with sessions() as s:
        photo = await make_media(s, provider)
        await s.commit()
    async with sessions() as first, sessions() as second:
        await TourService(first).get_own(provider, tour.id, for_update=True)
        for i in range(10):
            await make_tour_image(first, tour, provider, sort_order=i)
        add = TourImageService(second, media_context(storage)).add(
            provider, tour.id, photo.id, None
        )
        assert await _refused_after(first, add) == "TOO_MANY_IMAGES"
    async with sessions() as s:
        item = await s.get(Media, photo.id)
        assert item is not None and item.attached_type is None  # still free to use


async def test_capacity_change_waits_for_a_reservation(sessions: Sessions) -> None:
    provider, _, date = await _setup(sessions)
    async with sessions() as first, sessions() as second:
        locked = await first.get(TourDate, date.id, with_for_update=True)
        assert locked is not None
        locked.reserved_capacity = 8
        await first.flush()
        change = TourService(second).update_date(provider, date.id, TourDateUpdate(capacity=5))
        assert await _refused_after(first, change) == "CAPACITY_BELOW_RESERVED"


async def test_adding_a_date_waits_for_a_delete(sessions: Sessions) -> None:
    provider, tour, date = await _setup(sessions)
    async with sessions() as first, sessions() as second:
        locked = await TourService(first).get_own(provider, tour.id, for_update=True)
        await first.delete(locked)
        await first.flush()
        body = TourDateCreate(date=date.date + timedelta(days=1), capacity=5)
        add = TourService(second).add_date(provider, tour.id, body)
        assert await _refused_after(first, add) == "NOT_FOUND"


async def test_a_change_of_a_date_holds_no_part_of_its_lock_while_it_waits(
    sessions: Sessions,
) -> None:
    """If it shared the date's lock, somebody else who shares it could never get the full one."""
    provider, _, date = await _setup(sessions)
    async with sessions() as first, sessions() as second:
        await first.get(TourDate, date.id, with_for_update={"read": True})
        change = TourService(second).update_date(provider, date.id, TourDateUpdate(capacity=7))
        task = asyncio.create_task(change)
        await asyncio.sleep(0.4)
        assert not task.done()
        await first.get(TourDate, date.id, with_for_update=True, populate_existing=True)
        await first.commit()
        changed, _ = await task
        assert changed.capacity == 7


async def test_many_changes_of_one_date_all_succeed(sessions: Sessions) -> None:
    provider, _, date = await _setup(sessions)

    async def change(capacity: int) -> None:
        async with sessions() as s:
            await TourService(s).update_date(provider, date.id, TourDateUpdate(capacity=capacity))

    for _ in range(5):
        await asyncio.gather(*(change(capacity) for capacity in range(5, 13)))


# --- prices --------------------------------------------------------------------------


async def test_a_price_change_waits_for_a_booking_in_progress(sessions: Sessions) -> None:
    provider, tour, date = await _setup(sessions)
    async with sessions() as s:
        live = await s.get_one(Tour, tour.id)
        live.status, live.published_at = TourStatus.published, utc_now()
        await s.commit()
    changes = (
        lambda s: TourService(s).set_price(provider, tour.id, Decimal(60)),
        lambda s: TourService(s).update_date(
            provider, date.id, TourDateUpdate(price_per_person=Decimal(70))
        ),
    )
    for change in changes:
        async with sessions() as booking, sessions() as pricing:
            held = await BookingRepository(booking).lock_public_tour(tour.id)
            assert held is not None
            task = asyncio.create_task(change(pricing))
            await asyncio.sleep(0.4)
            assert not task.done()
            await booking.commit()
            await task
    async with sessions() as s:
        fresh = await s.get_one(Tour, tour.id)
        assert (fresh.price_per_person, fresh.from_price) == (60, 70)


async def test_overlapping_changes_are_logged_in_their_real_order(sessions: Sessions) -> None:
    """The one that began first gets the lock second. By the time its transaction began, its
    change would be the earlier one, and the price in between would come out wrong."""
    provider, tour, date = await _setup(sessions)
    async with sessions() as early, sessions() as late:
        await early.connection()
        await early.scalar(select(func.now()))  # its transaction begins here
        await asyncio.sleep(0.05)
        await TourService(late).set_price(provider, tour.id, Decimal(60))
        between = utc_now()
        await asyncio.sleep(0.05)
        await TourService(early).set_price(provider, tour.id, Decimal(70))
    async with sessions() as s:
        fresh, day = await s.get_one(Tour, tour.id), await s.get_one(TourDate, date.id)
        log = await s.scalars(select(PriceChange).order_by(PriceChange.created_at))
        assert [(r.old_price, r.new_price) for r in log] == [(50, 60), (60, 70)]
        assert price_at(await price_log(s, fresh), fresh, day, between) == 60
        assert price_at(await price_log(s, fresh), fresh, day, between - timedelta(days=1)) == 50


async def test_a_date_made_during_a_price_change_starts_with_the_new_price(
    sessions: Sessions,
) -> None:
    provider, tour, date = await _setup(sessions)
    async with sessions() as adding, sessions() as pricing:
        await adding.scalar(select(func.now()))
        await asyncio.sleep(0.05)
        await TourService(pricing).set_price(provider, tour.id, Decimal(60))
        body = TourDateCreate(date=date.date + timedelta(days=1), capacity=5)
        new, _ = await TourService(adding).add_date(provider, tour.id, body)
    async with sessions() as s:
        fresh, day = await s.get_one(Tour, tour.id), await s.get_one(TourDate, new.id)
        assert price_at(await price_log(s, fresh), fresh, day, utc_now() - timedelta(days=30)) == 60


async def test_two_date_edits_at_once_leave_the_right_from_price(sessions: Sessions) -> None:
    provider, tour, first = await _setup(sessions)
    async with sessions() as s:
        second = await make_tour_date(s, await s.get_one(Tour, tour.id), days_from_now=8)
        await s.commit()

    async def price(date: TourDate, value: int) -> None:
        async with sessions() as s:
            body = TourDateUpdate(price_per_person=Decimal(value))
            await TourService(s).update_date(provider, date.id, body)

    for low, high in ((30, 40), (45, 35), (70, 80), (95, 90)):
        await asyncio.gather(price(first, low), price(second, high))
        async with sessions() as s:
            assert (await s.get_one(Tour, tour.id)).from_price == min(low, high)
