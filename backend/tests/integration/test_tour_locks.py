"""One request holds a row lock while another wants to change the same thing.

Each test proves the second request waits and then sees the first one's result."""

import asyncio
from collections.abc import Coroutine
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.core.storage import LocalStorage
from app.modules.media.models import Media
from app.modules.tours.images import TourImageService
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.tours.schemas import TourDateCreate, TourDateUpdate, TourUpdate
from app.modules.tours.service import TourService
from app.modules.users.models import User
from tests.factories import make_provider, make_tour, make_tour_date, make_tour_image
from tests.helpers import image_bytes, media_context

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


async def test_image_limit_is_rechecked_under_the_lock(sessions: Sessions, tmp_path: Path) -> None:
    provider, tour, _ = await _setup(sessions)
    storage = LocalStorage(str(tmp_path), "http://test")
    async with sessions() as first, sessions() as second:
        await TourService(first).get_own(provider, tour.id, for_update=True)
        for i in range(10):
            await make_tour_image(first, tour, provider, sort_order=i)
        upload = TourImageService(second, media_context(storage)).upload(
            provider, tour.id, image_bytes(), None
        )
        assert await _refused_after(first, upload) == "TOO_MANY_IMAGES"
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]  # noqa: ASYNC240


async def test_saving_an_image_holds_no_lock(sessions: Sessions, tmp_path: Path) -> None:
    provider, tour, _ = await _setup(sessions)

    class SlowStorage(LocalStorage):
        async def save(self, key: str, data: bytes, **headers: Any) -> None:
            async with sessions() as other:  # fails at once if the upload holds the tour
                await other.execute(
                    select(Tour).where(Tour.id == tour.id).with_for_update(nowait=True)
                )
            await super().save(key, data, **headers)

    async with sessions() as s:
        storage = SlowStorage(str(tmp_path), "http://test")
        image = await TourImageService(s, media_context(storage)).upload(
            provider, tour.id, image_bytes(), None
        )
        item = await s.get(Media, image.media_id)
        assert item is not None
    assert all((tmp_path / v["key"]).is_file() for v in item.variants.values())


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
